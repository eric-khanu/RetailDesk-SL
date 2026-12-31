
from django.core.exceptions import ValidationError
from django.db import models


class StoreScopedQuerySet(models.QuerySet):
    """
    QuerySet helpers for models containing a `store` foreign key.

    Usage:
        Product.objects.for_store(store)
        Sale.objects.for_store(store).active()
    """

    def for_store(self, store):
        """
        Return records belonging to the supplied store.

        Passing None returns an empty queryset instead of exposing
        records from every tenant.
        """
        if store is None:
            return self.none()

        store_id = getattr(store, "pk", store)

        if store_id is None:
            return self.none()

        return self.filter(store_id=store_id)

    def exclude_store(self, store):
        """
        Exclude records belonging to one store.
        """
        if store is None:
            return self

        store_id = getattr(store, "pk", store)

        if store_id is None:
            return self

        return self.exclude(store_id=store_id)

    def for_store_or_none(self, store):
        """
        Explicit alias for tenant-safe filtering.
        """
        return self.for_store(store)

    def get_for_store(self, store, **kwargs):
        """
        Retrieve one record while enforcing store ownership.
        """
        if store is None:
            raise self.model.DoesNotExist(
                f"{self.model.__name__} matching query does not exist."
            )

        return self.for_store(store).get(**kwargs)

    def create_for_store(self, store, **kwargs):
        """
        Create a record with its store assigned by the caller.

        A conflicting store supplied in kwargs is rejected.
        """
        if store is None:
            raise ValidationError("A valid store is required.")

        store_id = getattr(store, "pk", store)

        if store_id is None:
            raise ValidationError("The store must be saved first.")

        supplied_store = kwargs.pop("store", None)
        supplied_store_id = (
            getattr(supplied_store, "pk", supplied_store)
            if supplied_store is not None
            else None
        )

        if supplied_store_id is not None and supplied_store_id != store_id:
            raise ValidationError(
                "The supplied store does not match the selected store."
            )

        return self.create(
            store_id=store_id,
            **kwargs,
        )

    def update_for_store(self, store, **kwargs):
        """
        Update records belonging only to the supplied store.

        Changing the store through this method is prohibited.
        """
        if "store" in kwargs or "store_id" in kwargs:
            raise ValidationError(
                "Changing a record's store through a scoped update "
                "is not permitted."
            )

        return self.for_store(store).update(**kwargs)

    def delete_for_store(self, store):
        """
        Delete records belonging only to the supplied store.

        Use cautiously. Financial and stock ledger records should
        normally be retained rather than deleted.
        """
        return self.for_store(store).delete()

    def bulk_create_for_store(self, store, objects, **kwargs):
        """
        Bulk-create objects while assigning the same store to each.

        Objects with a conflicting store are rejected.
        """
        if store is None:
            raise ValidationError("A valid store is required.")

        store_id = getattr(store, "pk", store)

        if store_id is None:
            raise ValidationError("The store must be saved first.")

        objects = list(objects)

        for obj in objects:
            existing_store_id = getattr(obj, "store_id", None)

            if (
                existing_store_id is not None
                and existing_store_id != store_id
            ):
                raise ValidationError(
                    "An object belongs to a different store."
                )

            obj.store_id = store_id

        return self.bulk_create(objects, **kwargs)


class StoreScopedManager(
    models.Manager.from_queryset(StoreScopedQuerySet)
):
    """
    Default manager for tenant-owned models.

    Example:

        class Product(models.Model):
            store = models.ForeignKey("stores.Store", ...)
            objects = StoreScopedManager()
    """

    def for_store(self, store):
        return self.get_queryset().for_store(store)

    def create_for_store(self, store, **kwargs):
        return self.get_queryset().create_for_store(
            store,
            **kwargs,
        )

    def get_for_store(self, store, **kwargs):
        return self.get_queryset().get_for_store(
            store,
            **kwargs,
        )
