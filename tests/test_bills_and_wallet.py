"""QR payments that feel real: paying only after the owner confirms, the owner collecting at the counter, and a
mechanic's bill that the owner pays (it becomes a service record and shows up in the vehicle's expenses)."""
from datetime import datetime, timedelta, timezone

from db import connect
from services.payments import QR_MINUTES
from tests.test_payments import PayCase


def token_of(url):
    return url.rsplit("/", 1)[1]


class WalletCase(PayCase):
    def qr(self, rental, user="renter01", **extra):
        self.as_user(user)
        return self.client.post(f"/api/rentals/{rental['id']}/payments",
                                json={"method": "gcash", "channel": "qr", **extra})

    def phone_pays(self, url, pin="1234"):
        return self.app.test_client().post(f"/api/gcash-demo/{token_of(url)}/approve", json={"pin": pin})


class TestPayOnlyAfterConfirm(WalletCase):
    """An online booking cannot be paid until the owner confirms it."""
    def paid_confirmed(self):
        rental = self.confirmed_booking()
        made = self.qr(rental).get_json()
        self.assertEqual(self.phone_pays(made["qr_url"]).status_code, 200)
        return rental

    def test_pending_booking_cannot_be_paid_by_qr_or_number(self):
        rental = self.book(self.vehicle()).get_json()
        res = self.qr(rental)
        self.assertEqual(res.status_code, 409)
        self.assertIn("once the owner confirms", res.get_json()["error"])
        self.assertEqual(self.start(rental, mobile="0917 123 4567").status_code, 409)
        self.assertEqual(self.rental_row(rental["id"])["payment_status"], "unpaid")

    def test_owner_cannot_record_cash_on_a_pending_online_booking(self):
        rental = self.book(self.vehicle()).get_json()
        self.as_user("owner01")
        res = self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash"})
        self.assertEqual(res.status_code, 409)

    def test_renter_can_pay_once_the_owner_confirms(self):
        rental = self.paid_confirmed()
        row = self.rental_row(rental["id"])
        self.assertEqual((row["status"], row["payment_status"]), ("confirmed", "paid"))

    def test_payment_goes_back_when_a_confirmed_booking_is_cancelled(self):
        rental = self.paid_confirmed()
        self.assertEqual(self.move(rental["id"], "cancelled").status_code, 200)
        self.assertEqual(self.rental_row(rental["id"])["payment_status"], "refunded")

    def test_waiting_qr_stops_working_when_the_booking_is_cancelled(self):
        rental = self.confirmed_booking()
        made = self.qr(rental).get_json()
        self.move(rental["id"], "cancelled")
        res = self.phone_pays(made["qr_url"])
        self.assertEqual(res.status_code, 409)

    def test_approve_shows_a_wallet_balance_that_drops_by_the_amount(self):
        rental = self.confirmed_booking()
        made = self.qr(rental).get_json()
        self.assertIn("expires_at", made)
        done = self.phone_pays(made["qr_url"]).get_json()
        wallet = done["wallet"]
        self.assertEqual(round(wallet["before"] - wallet["after"], 2), done["amount"])
        self.assertGreaterEqual(wallet["after"], 500)


class TestOwnerCollects(WalletCase):
    def test_owner_collects_a_walk_in_payment_by_qr(self):
        self.as_user("owner01")
        v = self.client.get("/api/vehicles").get_json()[0]
        walkin = self.client.post("/api/rentals", json={"vehicle_id": v["id"], "customer_name": "Juan Dela Cruz",
                                                         "start_date": "2027-03-01", "end_date": "2027-03-02"}).get_json()
        made = self.qr(walkin, user="owner01", amount=500)
        self.assertEqual(made.status_code, 201)
        body = made.get_json()
        image = self.client.get(f"/api/payments/{body['id']}/qr.svg")  # the owner can show the code
        self.assertEqual((image.status_code, image.mimetype), (200, "image/svg+xml"))
        self.assertEqual(self.phone_pays(body["qr_url"]).status_code, 200)
        self.assertEqual(self.client.get(f"/api/payments/{body['id']}").get_json()["status"], "paid")
        row = self.rental_row(walkin["id"])
        self.assertEqual(row["paid_amount"], 500)

    def test_owner_may_collect_less_than_a_renters_down_payment(self):
        rental = self.confirmed_booking()
        self.assertEqual(self.qr(rental, user="owner01", amount=100).status_code, 201)
        self.assertEqual(self.qr(rental, user="renter01", amount=100).status_code, 400)  # renters keep the 30% rule

    def test_only_the_person_who_started_it_can_see_the_qr_image(self):
        rental = self.confirmed_booking()
        body = self.qr(rental, user="owner01").get_json()
        self.as_user("renter01")
        self.assertEqual(self.client.get(f"/api/payments/{body['id']}/qr.svg").status_code, 403)

    def test_mechanic_and_driver_cannot_collect(self):
        rental = self.confirmed_booking()
        for user in ("mechanic01", "driver01"):
            self.assertEqual(self.qr(rental, user=user).status_code, 403, user)


class BillCase(WalletCase):
    BILL = {"category": "Brakes", "description": "Replace front brake pads", "service_date": "2026-12-05",
            "odometer_km": 52000, "cost": 2400}

    def make_bill(self, user="mechanic01", **override):
        v = self.vehicle()
        self.as_user(user)
        return self.client.post("/api/bills", json={**self.BILL, "vehicle_id": v["id"], **override})

    def phone_bill(self, url, pin="1234"):
        return self.app.test_client().post(f"/api/bill-demo/{token_of(url)}/approve", json={"pin": pin})

    def ledger_total(self, vehicle_id):
        self.as_user("owner01")
        rows = self.client.get("/api/maintenance/records?limit=200").get_json()
        return sum(r["cost"] for r in rows if r["vehicle_id"] == vehicle_id and r["description"] == self.BILL["description"])


class TestBills(BillCase):
    def test_mechanic_makes_a_bill_with_a_qr(self):
        res = self.make_bill()
        self.assertEqual(res.status_code, 201)
        bill = res.get_json()
        self.assertEqual((bill["status"], bill["amount"], bill["qr_active"]), ("pending", 2400, True))
        self.assertIn("/bill/", bill["qr_url"])
        self.assertNotIn("qr_token", bill)
        image = self.client.get(f"/api/bills/{bill['id']}/qr.svg")
        self.assertEqual((image.status_code, image.mimetype), (200, "image/svg+xml"))

    def test_only_a_mechanic_can_make_a_bill_and_it_must_be_more_than_zero(self):
        for user in ("owner01", "driver01", "renter01"):
            self.assertEqual(self.make_bill(user=user).status_code, 403, user)
        self.assertEqual(self.make_bill(cost=0).status_code, 400)

    def test_paying_the_bill_creates_a_service_record_in_the_expenses(self):
        bill = self.make_bill().get_json()
        v = self.vehicle()
        before = self.ledger_total(v["id"])
        done = self.phone_bill(bill["qr_url"])
        self.assertEqual(done.status_code, 200)
        paid = done.get_json()
        self.assertEqual(paid["status"], "paid")
        self.assertTrue(paid["reference"].startswith("BILL-"))
        self.assertEqual(round(paid["wallet"]["before"] - paid["wallet"]["after"], 2), 2400)
        self.assertEqual(self.ledger_total(v["id"]), before + 2400)
        self.as_user("owner01")
        ledger = self.client.get(f"/api/vehicles/{v['id']}/expenses?limit=50")
        self.assertEqual(ledger.status_code, 200)
        self.assertTrue(any(i["description"] == self.BILL["description"] and i["amount"] == 2400 for i in ledger.get_json()["items"]))

    def test_a_paid_bill_cannot_be_paid_twice(self):
        bill = self.make_bill().get_json()
        self.phone_bill(bill["qr_url"])
        again = self.phone_bill(bill["qr_url"])
        self.assertEqual(again.status_code, 409)
        self.assertEqual(self.ledger_total(self.vehicle()["id"]), 2400)

    def test_a_declined_pin_says_no_longer_valid_not_not_found(self):
        bill = self.make_bill().get_json()
        declined = self.phone_bill(bill["qr_url"], pin="0000")
        self.assertEqual(declined.status_code, 410)
        self.assertIn("no longer valid", declined.get_json()["error"])
        phone = self.app.test_client()
        page = phone.get(f"/bill/{token_of(bill['qr_url'])}")
        self.assertEqual(page.status_code, 410)  # the old code is kept: it is "no longer valid", not "not found"
        self.assertIn("no longer valid", page.get_data(as_text=True))
        self.assertNotIn("was not found", page.get_data(as_text=True))
        retry = self.phone_bill(bill["qr_url"])
        self.assertEqual(retry.status_code, 410)
        self.assertEqual(self.ledger_total(self.vehicle()["id"]), 0)

    def test_a_new_qr_replaces_the_old_one_and_works(self):
        bill = self.make_bill().get_json()
        self.phone_bill(bill["qr_url"], pin="0000")
        self.as_user("owner01")
        fresh = self.client.post(f"/api/bills/{bill['id']}/qr")
        self.assertEqual(fresh.status_code, 201)
        self.assertEqual(self.phone_bill(bill["qr_url"]).status_code, 410)  # old code stays dead
        self.assertEqual(self.phone_bill(fresh.get_json()["qr_url"]).status_code, 200)

    def test_a_code_that_never_existed_is_404(self):
        phone = self.app.test_client()
        self.assertEqual(phone.get("/bill/not-a-real-code").status_code, 404)
        self.assertEqual(phone.post("/api/bill-demo/not-a-real-code/approve", json={"pin": "1234"}).status_code, 404)

    def test_expired_code_cannot_be_paid_and_can_be_replaced(self):
        bill = self.make_bill().get_json()
        old = (datetime.now(timezone.utc) - timedelta(minutes=QR_MINUTES + 1)).isoformat(timespec="seconds")
        conn = connect(self.app.config["DATABASE"])
        conn.execute("UPDATE bill_codes SET created_at = ?", (old,))
        conn.commit()
        conn.close()
        res = self.phone_bill(bill["qr_url"])
        self.assertEqual(res.status_code, 410)
        self.assertIn("expired", res.get_json()["error"])
        self.as_user("mechanic01")
        self.assertFalse(next(b for b in self.client.get("/api/bills").get_json() if b["id"] == bill["id"])["qr_active"])
        self.assertEqual(self.client.get(f"/api/bills/{bill['id']}/qr.svg").status_code, 409)
        fresh = self.client.post(f"/api/bills/{bill['id']}/qr").get_json()
        self.assertEqual(self.phone_bill(fresh["qr_url"]).status_code, 200)

    def test_pin_must_be_four_digits(self):
        bill = self.make_bill().get_json()
        self.assertEqual(self.phone_bill(bill["qr_url"], pin="12").status_code, 400)

    def test_cancelling_voids_the_code(self):
        bill = self.make_bill().get_json()
        self.assertEqual(self.client.post(f"/api/bills/{bill['id']}/cancel").get_json()["status"], "cancelled")
        self.assertEqual(self.phone_bill(bill["qr_url"]).status_code, 410)
        self.assertEqual(self.client.post(f"/api/bills/{bill['id']}/cancel").status_code, 409)

    def test_who_can_see_which_bills(self):
        bill = self.make_bill().get_json()
        self.as_user("owner01")
        self.assertEqual([b["id"] for b in self.client.get("/api/bills").get_json()], [bill["id"]])
        self.as_user("mechanic02")
        self.assertEqual(self.client.get("/api/bills").get_json(), [])  # another mechanic sees none of it
        self.assertEqual(self.client.get(f"/api/bills/{bill['id']}").status_code, 403)
        self.assertEqual(self.client.post(f"/api/bills/{bill['id']}/cancel").status_code, 403)
        for user in ("driver01", "renter01"):
            self.as_user(user)
            self.assertEqual(self.client.get("/api/bills").status_code, 403, user)

    def test_bill_filter_and_pages(self):
        self.make_bill()
        self.as_user("owner01")
        self.assertEqual(len(self.client.get("/api/bills?status=pending").get_json()), 1)
        self.assertEqual(self.client.get("/api/bills?status=paid").get_json(), [])
        self.assertEqual(self.client.get("/api/bills?status=bogus").status_code, 400)

    def test_wallet_page_shows_balance_amount_and_countdown(self):
        bill = self.make_bill().get_json()
        html = self.app.test_client().get(f"/bill/{token_of(bill['qr_url'])}").get_data(as_text=True)
        for text in ("Your GCash balance", "₱2,400.00", 'id="wallet-countdown"', "Continue to PIN"):
            self.assertIn(text, html)
        self.assertNotIn("password", html.lower().replace("type=\"password\"", ""))  # the PIN box is the only secret field


if __name__ == "__main__":
    import unittest
    unittest.main()
