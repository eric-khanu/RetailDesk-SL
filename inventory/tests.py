from django.test import TestCase
from django.contrib.auth import get_user_model
from stores.models import Store
from inventory.models import Category, Product
from inventory.services import generate_sku
class TenantSKUTests(TestCase):
    def test_sku_is_store_prefixed(self):
        U=get_user_model()
        owner=U.objects.create_user(username="owner",password="LongPassword!234",role="owner")
        store=Store.objects.create(owner=owner,name="Pharmacy One",code="PHM")
        owner.store=store; owner.is_store_owner=True; owner.save()
        cat=Category.objects.create(store=store,name="Medicine",code="MED",slug="medicine")
        self.assertTrue(generate_sku(store,cat).startswith("PHM-MED-"))
