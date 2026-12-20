"""Down payments and part payments, the QR way of paying, and the upgrade of older databases."""
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone

from db import connect, init_db
from services.payments import QR_MINUTES
from tests.test_payments import MOBILE, PayCase


class PartCase(PayCase):
    def pay_part(self, rental, amount, channel="number", user="renter01"):
        """Start and finish a GCash payment of `amount`. Returns the confirm response."""
        started = self.start(rental, user=user, amount=amount, channel=channel)
        self.assertEqual(started.status_code, 201, started.get_data(as_text=True))
        body = started.get_json()
        return self.confirm(body["id"], body["demo_otp"], user=user)

    def row(self, rental):
        return self.rental_row(rental["id"])


class TestAmountRules(PartCase):
    def test_first_payment_must_be_a_down_payment_or_full(self):
        rental = self.confirmed_booking()
        total = rental["total_price"]
        too_small = self.start(rental, amount=round(total * 0.2, 2))
        self.assertEqual(too_small.status_code, 400)
        self.assertIn("30% down payment", too_small.get_json()["error"])
        self.assertEqual(self.start(rental, amount=round(total * 0.3, 2)).status_code, 201)

    def test_down_payment_leaves_a_balance_and_status_partial(self):
        rental = self.confirmed_booking()
        down = round(rental["total_price"] * 0.3, 2)
        done = self.pay_part(rental, down).get_json()
        self.assertEqual((done["status"], done["amount"]), ("paid", down))
        row = self.row(rental)
        self.assertEqual(row["payment_status"], "partial")
        self.assertAlmostEqual(row["paid_amount"], down, places=2)
        self.assertAlmostEqual(row["balance"], rental["total_price"] - down, places=2)

    def test_pay_the_rest_in_parts_until_fully_paid(self):
        rental = self.confirmed_booking()
        total = rental["total_price"]
        down = round(total * 0.3, 2)
        self.pay_part(rental, down)
        self.assertEqual(self.start(rental, amount=50).status_code, 400)  # below the 100 peso minimum part
        self.pay_part(rental, 1000)
        self.assertEqual(self.row(rental)["payment_status"], "partial")
        rest = round(total - down - 1000, 2)
        self.assertEqual(self.pay_part(rental, rest).get_json()["status"], "paid")
        row = self.row(rental)
        self.assertEqual((row["payment_status"], row["balance"]), ("paid", 0))
        self.assertEqual(self.start(rental).status_code, 409)  # nothing left to pay

    def test_amount_cannot_pass_the_balance_or_be_nonsense(self):
        rental = self.confirmed_booking()
        for bad in (0, -5, "abc", "nan", "inf", rental["total_price"] + 1):
            self.assertEqual(self.start(rental, amount=bad).status_code, 400, bad)

    def test_last_small_balance_is_allowed_below_the_minimum(self):
        rental = self.confirmed_booking()
        total = rental["total_price"]
        self.pay_part(rental, round(total - 40, 2))
        self.assertEqual(self.pay_part(rental, 40).get_json()["status"], "paid")

    def test_owner_cash_can_be_any_part_and_clears_with_gcash(self):
        rental = self.confirmed_booking()
        self.as_user("owner01")
        res = self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash", "amount": 50})
        self.assertEqual((res.status_code, res.get_json()["amount"]), (201, 50))
        too_much = self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash", "amount": rental["total_price"]})
        self.assertEqual(too_much.status_code, 400)
        self.assertEqual(self.row(rental)["payment_status"], "partial")
        rest = round(rental["total_price"] - 50, 2)
        self.assertEqual(self.pay_part(rental, rest).get_json()["status"], "paid")

    def test_cancelling_refunds_every_part(self):
        rental = self.confirmed_booking()
        self.pay_part(rental, round(rental["total_price"] * 0.3, 2))
        self.pay_part(rental, 500)
        self.move(rental["id"], "cancelled")
        self.assertEqual(self.row(rental)["payment_status"], "refunded")
        self.as_user("owner01")
        refunded = self.client.get("/api/payments?status=refunded&limit=50").get_json()
        self.assertEqual(len([p for p in refunded if p["rental_id"] == rental["id"]]), 2)

    def test_summary_treats_a_partly_paid_booking_as_still_owing(self):
        rental = self.confirmed_booking()
        self.as_user("renter01")
        before = self.client.get("/api/summary").get_json()["to_pay"]
        self.pay_part(rental, round(rental["total_price"] * 0.3, 2))
        self.as_user("renter01")
        self.assertEqual(self.client.get("/api/summary").get_json()["to_pay"], before)  # still owes the rest
        self.pay_part(rental, round(rental["total_price"] * 0.7, 2))
        self.as_user("renter01")
        self.assertEqual(self.client.get("/api/summary").get_json()["to_pay"], before - 1)

    def test_checkout_page_offers_a_down_payment_only_before_the_first_payment(self):
        rental = self.confirmed_booking()
        self.as_user("renter01")
        html = self.client.get(f"/pay/{rental['id']}").get_data(as_text=True)
        self.assertIn("Down payment", html)
        self.assertIn("Pay in full", html)
        self.pay_part(rental, round(rental["total_price"] * 0.3, 2))
        self.as_user("renter01")
        html = self.client.get(f"/pay/{rental['id']}").get_data(as_text=True)
        self.assertNotIn("Down payment", html)
        self.assertIn("Pay the balance", html)
        self.assertIn("Already paid", html)

    def test_receipt_shows_balance_left(self):
        rental = self.confirmed_booking()
        payment = self.pay_part(rental, round(rental["total_price"] * 0.3, 2)).get_json()
        self.as_user("renter01")
        html = self.client.get(f"/receipt/{payment['id']}").get_data(as_text=True)
        self.assertIn("Balance left", html)
        self.assertIn("Paid so far", html)
        self.assertNotIn("Fully paid", html)


class TestQrPayment(PartCase):
    def start_qr(self, rental, user="renter01", **extra):
        self.as_user(user)
        return self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "gcash", "channel": "qr", **extra})

    def token_of(self, qr_url):
        return qr_url.rsplit("/", 1)[1]

    def test_qr_payment_start_scan_and_approve(self):
        rental = self.confirmed_booking()
        res = self.start_qr(rental)
        self.assertEqual(res.status_code, 201)
        body = res.get_json()
        self.assertEqual((body["status"], body["channel"], body["amount"]), ("pending", "qr", rental["total_price"]))
        self.assertIn("/gcash/", body["qr_url"])
        token = self.token_of(body["qr_url"])
        self.assertNotIn("qr_token", body)
        self.as_user("owner01")
        self.assertNotIn(token, self.client.get("/api/payments?limit=100").get_data(as_text=True))  # never in lists
        self.assertNotIn(token, self.client.get(f"/api/payments/{body['id']}").get_data(as_text=True))
        self.as_user("renter01")
        phone = self.app.test_client()  # the phone is a different browser with no login
        page = phone.get(f"/gcash/{token}")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Practice screen", page.get_data(as_text=True))
        self.assertIn(f"{rental['total_price']:,.2f}", page.get_data(as_text=True))
        self.assertEqual(phone.post(f"/api/gcash-demo/{token}/approve", json={"pin": "12"}).status_code, 400)
        paid = phone.post(f"/api/gcash-demo/{token}/approve", json={"pin": "4821"})
        self.assertEqual(paid.status_code, 200)
        self.assertEqual(paid.get_json()["status"], "paid")
        self.as_user("renter01")
        self.assertEqual(self.client.get(f"/api/payments/{body['id']}").get_json()["status"], "paid")  # what the checkout page polls
        self.assertEqual(self.row(rental)["payment_status"], "paid")
        self.assertEqual(phone.post(f"/api/gcash-demo/{token}/approve", json={"pin": "4821"}).status_code, 409)  # only once

    def test_qr_part_payment_and_declined_pin(self):
        rental = self.confirmed_booking()
        token = self.token_of(self.start_qr(rental, amount=round(rental["total_price"] * 0.3, 2)).get_json()["qr_url"])
        phone = self.app.test_client()
        declined = phone.post(f"/api/gcash-demo/{token}/approve", json={"pin": "0000"})
        self.assertEqual(declined.status_code, 409)
        self.assertIn("not enough balance", declined.get_json()["error"])
        self.assertEqual(self.row(rental)["payment_status"], "unpaid")
        page = phone.get(f"/gcash/{token}")  # the code is kept, so the page can say it is no longer valid (not "not found")
        self.assertEqual(page.status_code, 410)
        self.assertIn("no longer valid", page.get_data(as_text=True))
        again = self.start_qr(rental, amount=round(rental["total_price"] * 0.3, 2)).get_json()
        self.app.test_client().post(f"/api/gcash-demo/{self.token_of(again['qr_url'])}/approve", json={"pin": "1111"})
        self.assertEqual(self.row(rental)["payment_status"], "partial")

    def test_starting_a_new_qr_voids_the_old_one(self):
        rental = self.confirmed_booking()
        old = self.token_of(self.start_qr(rental).get_json()["qr_url"])
        self.start_qr(rental)
        self.assertEqual(self.app.test_client().post(f"/api/gcash-demo/{old}/approve", json={"pin": "1234"}).status_code, 409)

    def test_expired_qr_cannot_be_paid(self):
        rental = self.confirmed_booking()
        body = self.start_qr(rental).get_json()
        old = (datetime.now(timezone.utc) - timedelta(minutes=QR_MINUTES + 1)).isoformat(timespec="seconds")
        conn = connect(self.app.config["DATABASE"])
        conn.execute("UPDATE payments SET created_at = ? WHERE id = ?", (old, body["id"]))
        conn.commit()
        conn.close()
        phone = self.app.test_client()
        page = phone.get(f"/gcash/{self.token_of(body['qr_url'])}")
        self.assertEqual(page.status_code, 410)  # it existed but is no longer good: not a 404
        self.assertIn("no longer valid", page.get_data(as_text=True))
        res = phone.post(f"/api/gcash-demo/{self.token_of(body['qr_url'])}/approve", json={"pin": "1234"})
        self.assertEqual(res.status_code, 409)
        self.assertIn("expired", res.get_json()["error"])

    def test_qr_image_only_for_the_renter_whose_payment_is_waiting(self):
        rental = self.confirmed_booking()
        body = self.start_qr(rental).get_json()
        self.as_user("renter01")
        svg = self.client.get(f"/api/payments/{body['id']}/qr.svg")
        self.assertEqual((svg.status_code, svg.mimetype), (200, "image/svg+xml"))
        for user in ("renter02", "owner01", "driver01"):
            self.as_user(user)
            self.assertEqual(self.client.get(f"/api/payments/{body['id']}/qr.svg").status_code, 403, user)
        self.as_user("renter02")
        self.assertEqual(self.client.get(f"/api/payments/{body['id']}").status_code, 403)
        self.as_user("owner01")
        self.assertEqual(self.client.get(f"/api/payments/{body['id']}").status_code, 200)
        self.paid_by_qr(body)
        self.as_user("renter01")
        self.assertEqual(self.client.get(f"/api/payments/{body['id']}/qr.svg").status_code, 400)

    def paid_by_qr(self, body):
        self.app.test_client().post(f"/api/gcash-demo/{self.token_of(body['qr_url'])}/approve", json={"pin": "5555"})

    def test_only_the_booking_renter_can_start_and_unknown_codes_are_404(self):
        rental = self.confirmed_booking()
        for user in ("renter02", "driver01"):  # the owner may collect at the counter: see test_bills_and_wallet
            self.assertEqual(self.start_qr(rental, user=user).status_code, 403, user)
        phone = self.app.test_client()
        self.assertEqual(phone.get("/gcash/not-a-real-code").status_code, 404)
        self.assertEqual(phone.post("/api/gcash-demo/not-a-real-code/approve", json={"pin": "1234"}).status_code, 404)

    def test_number_payments_cannot_be_approved_through_the_qr_door(self):
        rental = self.confirmed_booking()
        started = self.start(rental).get_json()
        conn = connect(self.app.config["DATABASE"])
        conn.execute("UPDATE payments SET qr_token = 'guess-me' WHERE id = ?", (started["id"],))
        conn.commit()
        conn.close()
        self.assertEqual(self.app.test_client().post("/api/gcash-demo/guess-me/approve", json={"pin": "1234"}).status_code, 404)

    def test_bad_channel_is_400(self):
        rental = self.confirmed_booking()
        self.as_user("renter01")
        res = self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "gcash", "channel": "telepathy"})
        self.assertEqual(res.status_code, 400)


class TestPaymentUpgrade(PartCase):
    def test_old_payments_table_gains_channel_and_qr_columns(self):
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        init_db(path)
        raw = sqlite3.connect(path)
        raw.executescript("""
            DROP TABLE payments;
            CREATE TABLE payments (id INTEGER PRIMARY KEY AUTOINCREMENT, rental_id INTEGER NOT NULL, user_id INTEGER,
                method TEXT NOT NULL, amount REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending', reference TEXT,
                mobile_last4 TEXT, otp_hash TEXT, attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, paid_at TEXT);
            INSERT INTO payments (rental_id, method, amount, status, created_at) VALUES (1, 'cash', 100, 'paid', 'x'), (1, 'gcash', 100, 'paid', 'x');
        """)
        raw.commit()
        raw.close()
        init_db(path)
        init_db(path)
        conn = connect(path)
        try:
            rows = {r["method"]: r["channel"] for r in conn.execute("SELECT method, channel FROM payments")}
            self.assertEqual(rows, {"cash": "cash", "gcash": "number"})
            conn.execute("SELECT qr_token FROM payments")
        finally:
            conn.close()
