from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from .models import (
    MAX_PAYMENT_PROOF_SIZE,
    PaymentProof,
    Plan,
)


ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}


def validate_file_signature(upload):
    """Check that the uploaded file content matches its extension."""

    extension = (
        "." + upload.name.rsplit(".", 1)[-1].lower()
        if "." in upload.name
        else ""
    )

    signatures = {
        ".jpg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
        ".pdf": lambda data: data.startswith(b"%PDF-"),
    }

    validator = signatures.get(extension)

    if validator is None:
        raise ValidationError(
            "Upload a JPG, JPEG, PNG or PDF file."
        )

    position = upload.tell()

    try:
        upload.seek(0)
        header = upload.read(8)
    finally:
        upload.seek(position)

    if not validator(header):
        raise ValidationError(
            "The uploaded file content does not match its extension."
        )


class PaymentProofForm(forms.ModelForm):
    """
    Store-owner payment submission form.

    Store ownership is established by the view, never by POST data.
    """

    class Meta:
        model = PaymentProof

        fields = (
            "plan",
            "method",
            "amount",
            "reference",
            "proof",
            "notes",
        )

        widgets = {
            "plan": forms.Select(
                attrs={"class": "form-select"},
            ),
            "method": forms.Select(
                attrs={"class": "form-select"},
            ),
            "amount": forms.NumberInput(
                attrs={
                    "class": "form-input",
                    "min": "0.01",
                    "step": "0.01",
                    "placeholder": "Enter payment amount",
                },
            ),
            "reference": forms.TextInput(
                attrs={
                    "class": "form-input",
                    "placeholder": "Transaction reference",
                    "maxlength": 120,
                },
            ),
            "proof": forms.ClearableFileInput(
                attrs={
                    "class": "form-input",
                    "accept": ".jpg,.jpeg,.png,.pdf",
                },
            ),
            "notes": forms.Textarea(
                attrs={
                    "class": "form-textarea",
                    "rows": 3,
                    "placeholder": "Optional payment notes",
                },
            ),
        }

        help_texts = {
            "plan": "Select the subscription plan you are paying for.",
            "amount": "Enter the exact amount transferred or deposited.",
            "reference": "Enter your transaction or payment reference.",
            "proof": "Upload JPG, PNG or PDF evidence. Maximum 5 MB.",
        }

    def __init__(self, *args, **kwargs):
        self.store = kwargs.pop("store", None)

        super().__init__(*args, **kwargs)

        if not self.store or not self.store.pk:
            raise ValueError(
                "PaymentProofForm requires a saved store."
            )

        if self.instance.pk:
            raise ValueError(
                "This form is only for new payment submissions."
            )

        self.fields["plan"].queryset = (
            Plan.objects.filter(
                is_active=True,
                is_trial=False,
                price__gt=Decimal("0.00"),
            ).order_by(
                "duration_days",
                "price",
                "name",
            )
        )

    def clean_plan(self):
        plan = self.cleaned_data.get("plan")

        if plan is None:
            raise ValidationError("Please select a subscription plan.")

        if not plan.is_active:
            raise ValidationError(
                "This subscription plan is no longer available."
            )

        if plan.is_trial or plan.price <= Decimal("0.00"):
            raise ValidationError(
                "Please select an active paid subscription plan."
            )

        return plan

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")

        if amount is None:
            return amount

        if amount <= Decimal("0.00"):
            raise ValidationError(
                "Payment amount must be greater than zero."
            )

        if amount.as_tuple().exponent < -2:
            raise ValidationError(
                "Payment amount cannot contain more than two decimal places."
            )

        return amount

    def clean_reference(self):
        reference = (
            self.cleaned_data.get("reference") or ""
        ).strip()

        if not reference:
            raise ValidationError(
                "Payment reference is required."
            )

        duplicate = (
            PaymentProof.objects
            .for_store(self.store)
            .filter(reference__iexact=reference)
            .exists()
        )

        if duplicate:
            raise ValidationError(
                "This payment reference has already been submitted."
            )

        return reference

    def clean_proof(self):
        proof = self.cleaned_data.get("proof")

        if not proof:
            raise ValidationError(
                "Please upload your payment evidence."
            )

        if proof.size > MAX_PAYMENT_PROOF_SIZE:
            raise ValidationError(
                "Payment evidence must not exceed 5 MB."
            )

        extension = (
            "." + proof.name.rsplit(".", 1)[-1].lower()
            if "." in proof.name
            else ""
        )

        if extension not in ALLOWED_EXTENSIONS:
            raise ValidationError(
                "Upload a JPG, JPEG, PNG or PDF file."
            )

        validate_file_signature(proof)

        return proof

    def clean(self):
        cleaned_data = super().clean()

        plan = cleaned_data.get("plan")
        amount = cleaned_data.get("amount")

        if plan and amount is not None:
            if amount != plan.price:
                self.add_error(
                    "amount",
                    (
                        f"The selected plan costs "
                        f"{plan.currency} {plan.price:.2f}. "
                        "Enter the exact plan amount."
                    ),
                )

        return cleaned_data

    def save(self, commit=True):
        if not self.is_valid():
            raise ValueError(
                "Cannot save an invalid payment proof form."
            )

        payment = super().save(commit=False)

        payment.store = self.store
        payment.status = PaymentProof.Status.PENDING
        payment.reviewed_by = None
        payment.reviewed_at = None
        payment.feedback = ""

        # Validate the complete model before saving.
        payment.full_clean()

        if commit:
            payment.save()

        return payment