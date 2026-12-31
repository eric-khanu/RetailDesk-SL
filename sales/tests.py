from django.test import TestCase
from django.contrib.auth import get_user_model
from stores.models import Store
from inventory.models import Category, Product
from sales.services import complete_sale
class SaleStockTests(TestCase):
    def test_piece_sale_decrements_base_units(self):
        U=get_user_model()
        owner=U.objects.create_user(username="owner",password="LongPassword!234",role="owner")
        store=Store.objects.create(owner=owner,name="Shop",code="SHP")
        owner.store=store; owner.save()
        cat=Category.objects.create(store=store,name="General",slug="general")
        p=Product.objects.create(store=store,category=cat,name="Soap",sku="SHP-GEN-000001",stock_base_units=20,piece_price=5)
        complete_sale(store=store,user=owner,lines=[{"product_id":p.pk,"quantity":3,"unit":"piece"}])
        p.refresh_from_db()
        self.assertEqual(p.stock_base_units,17)
