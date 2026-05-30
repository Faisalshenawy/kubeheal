import random
from locust import HttpUser, task, between


PRODUCT_IDS = [
    "OLJCESPC7Z",
    "66VCHSJNUP",
    "1YMWWN1N4O",
    "2ZYFJ3GM2N",
    "0PUK6V6EV0",
    "LS4PSXUNUM",
    "9SIQT8TOJO",
    "L9ECAV7KIM",
]


class OnlineBoutiqueUser(HttpUser):
    # Simulate user thinking time between requests
    wait_time = between(1, 3)

    @task(10)
    def browse_and_view_products(self):
        """Normal browsing scenario: frontend + product catalog."""
        self.client.get("/", name="/")

        product_id = random.choice(PRODUCT_IDS)
        self.client.get(f"/product/{product_id}", name="/product/[id]")

    @task(5)
    def add_to_cart(self):
        """Add product to cart without checkout."""
        product_id = random.choice(PRODUCT_IDS)

        self.client.post(
            "/cart",
            data={
                "product_id": product_id,
                "quantity": random.randint(1, 3),
            },
            name="/cart POST add item",
        )

        self.client.get("/cart", name="/cart GET")

    @task(2)
    def change_currency(self):
        """Change currency: hits currency service."""
        currencies = ["USD", "EUR", "JPY", "GBP"]

        self.client.post(
            "/setCurrency",
            data={
                "currency_code": random.choice(currencies),
            },
            name="/setCurrency",
        )

    @task(1)
    def checkout(self):
        """Checkout scenario: cart + checkout + payment + shipping."""
        product_id = random.choice(PRODUCT_IDS)

        # Add item to cart first
        self.client.post(
            "/cart",
            data={
                "product_id": product_id,
                "quantity": 1,
            },
            name="/cart POST before checkout",
        )

        # Correct checkout endpoint for Online Boutique
        self.client.post(
            "/cart/checkout",
            data={
                "email": "faisal@example.com",
                "street_address": "123 DevOps St",
                "zip_code": "12345",
                "city": "Kuwait City",
                "state": "Kuwait",
                "country": "Kuwait",
                "credit_card_number": "4111111111111111",
                "credit_card_expiration_month": "12",
                "credit_card_expiration_year": "2026",
                "credit_card_cvv": "123",
            },
            name="/cart/checkout",
        )