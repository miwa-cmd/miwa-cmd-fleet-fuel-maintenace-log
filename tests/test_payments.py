"""Demo payments: GCash (simulated) and cash, refunds, who may pay, and the checkout and receipt pages."""
import unittest

from exceptions import ValidationError
from services.validation import normalize_mobile
from tests.test_rentals import RentalCase

MOBILE = "0917 123 4567"


class PayCase(RentalCase):
    def confirmed_booking(self, user="renter01", start="2027-02-10", end="2027-02-12"):
        v = self.vehicle()
        rental = self.book(v, start, end, user).get_json()
        self.assertEqual(self.move(rental["id"], "confirmed").status_code, 200)
        return rental

    def start(self, rental, user="renter01", **body):
        self.as_user(user)
        return self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "gcash", "mobile": MOBILE, **body})

    def confirm(self, payment_id, otp, user="renter01"):
        self.as_user(user)
        return self.client.post(f"/api/payments/{payment_id}/confirm", json={"otp": otp})

    def paid(self, rental, mobile=MOBILE):
        started = self.start(rental, mobile=mobile).get_json()
        return self.confirm(started["id"], started["demo_otp"]).get_json()

    def rental_row(self, rental_id):
        self.as_user("owner01")
        return next(r for r in self.client.get("/api/rentals?limit=100").get_json() if r["id"] == rental_id)


class TestGcashDemo(PayCase):
    def test_full_flow_pays_the_bookings_total(self):
        rental = self.confirmed_booking()
        res = self.start(rental)  # no amount given: the whole balance
        self.assertEqual(res.status_code, 201)
        started = res.get_json()
        self.assertEqual((started["status"], started["amount"]), ("pending", rental["total_price"]))
        self.assertRegex(started["demo_otp"], r"^\d{6}$")
        self.assertTrue(started["mobile_masked"].endswith("4567"))
        self.assertNotIn("otp_hash", started)
        self.assertNotIn("09171234567", str(started))  # the full number is never kept or shown
        done = self.confirm(started["id"], started["demo_otp"]).get_json()
        self.assertEqual(done["status"], "paid")
        self.assertTrue(done["reference"].startswith("DEMO-"))
        row = self.rental_row(rental["id"])
        self.assertEqual((row["payment_status"], row["payment_id"]), ("paid", done["id"]))

    def test_cannot_pay_twice(self):
        rental = self.confirmed_booking()
        self.paid(rental)
        self.assertEqual(self.start(rental).status_code, 409)

    def test_wrong_code_three_times_cancels_the_payment(self):
        rental = self.confirmed_booking()
        started = self.start(rental).get_json()
        wrong = "000000" if started["demo_otp"] != "000000" else "111111"
        first = self.confirm(started["id"], wrong)
        self.assertEqual(first.status_code, 400)
        self.assertIn("2 tries left", first.get_json()["error"])
        self.assertIn("1 try left", self.confirm(started["id"], wrong).get_json()["error"])
        last = self.confirm(started["id"], wrong)
        self.assertEqual(last.status_code, 400)
        self.assertIn("start the payment again", last.get_json()["error"])
        self.assertEqual(self.confirm(started["id"], started["demo_otp"]).status_code, 409)  # even the right code is too late
        self.assertEqual(self.rental_row(rental["id"])["payment_status"], "unpaid")

    def test_number_ending_0000_is_declined(self):
        rental = self.confirmed_booking()
        started = self.start(rental, mobile="0917 123 0000").get_json()
        res = self.confirm(started["id"], started["demo_otp"])
        self.assertEqual(res.status_code, 409)
        self.assertIn("not enough balance", res.get_json()["error"])
        self.assertEqual(self.rental_row(rental["id"])["payment_status"], "unpaid")
        retry = self.paid(rental)  # trying again with a good number works
        self.assertEqual(retry["status"], "paid")

    def test_starting_again_voids_the_earlier_attempt(self):
        rental = self.confirmed_booking()
        old = self.start(rental).get_json()
        new = self.start(rental).get_json()
        self.assertEqual(self.confirm(old["id"], old["demo_otp"]).status_code, 409)
        self.assertEqual(self.confirm(new["id"], new["demo_otp"]).get_json()["status"], "paid")

    def test_bad_mobile_number_is_400(self):
        rental = self.confirmed_booking()
        for bad in ("12345", "", "0817 123 4567", "abc"):
            self.assertEqual(self.start(rental, mobile=bad).status_code, 400, bad)

    def test_a_pending_booking_cannot_be_paid_until_confirmed_and_a_closed_one_never(self):
        pending = self.book(self.vehicle()).get_json()
        self.assertEqual(self.start(pending).status_code, 409)  # the owner has not confirmed yet
        self.move(pending["id"], "confirmed")
        self.assertEqual(self.start(pending).status_code, 201)
        self.move(pending["id"], "cancelled")
        self.assertEqual(self.start(pending).status_code, 409)


class TestWhoCanPay(PayCase):
    def test_only_the_booking_renter_can_pay_with_gcash(self):
        rental = self.confirmed_booking()
        self.assertEqual(self.start(rental, user="renter02").status_code, 403)
        self.assertEqual(self.start(rental, user="owner01").status_code, 403)
        self.assertEqual(self.start(rental, user="driver01").status_code, 403)
        started = self.start(rental).get_json()
        self.assertEqual(self.confirm(started["id"], started["demo_otp"], user="renter02").status_code, 403)
        self.assertEqual(self.confirm(started["id"], started["demo_otp"], user="owner01").status_code, 403)

    def test_cash_is_owner_only_and_once(self):
        rental = self.confirmed_booking()
        self.as_user("renter01")
        self.assertEqual(self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash"}).status_code, 403)
        self.as_user("owner01")
        res = self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual((res.get_json()["status"], res.get_json()["method"]), ("paid", "cash"))
        self.assertTrue(res.get_json()["reference"].startswith("CASH-"))
        self.assertEqual(self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash"}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "bitcoin"}).status_code, 400)

    def test_walk_in_booking_can_be_paid_in_cash(self):
        v = self.vehicle()
        walk_in = self.client.post("/api/rentals", json={"vehicle_id": v["id"], "customer_name": "Aling Nena",
                                                         "start_date": "2027-06-01", "end_date": "2027-06-01"}).get_json()
        res = self.client.post(f"/api/rentals/{walk_in['id']}/payments", json={"method": "cash"})
        self.assertEqual(res.status_code, 201)

    def test_unknown_rental_is_404(self):
        self.as_user("owner01")
        self.assertEqual(self.client.post("/api/rentals/99999/payments", json={"method": "cash"}).status_code, 404)


class TestRefundAndLists(PayCase):
    def test_cancelling_a_paid_booking_refunds_it(self):
        rental = self.confirmed_booking()
        payment = self.paid(rental)
        self.assertEqual(self.move(rental["id"], "cancelled").status_code, 200)
        self.assertEqual(self.rental_row(rental["id"])["payment_status"], "refunded")
        self.as_user("owner01")
        refunded = self.client.get("/api/payments?status=refunded&limit=50").get_json()
        self.assertIn(payment["id"], [p["id"] for p in refunded])

    def test_lists_are_scoped_and_summary_adds_up(self):
        mine = self.confirmed_booking(user="renter01")
        theirs = self.confirmed_booking(user="renter02", start="2027-08-01", end="2027-08-01")
        self.paid(mine)
        self.as_user("renter02")
        started = self.client.post(f"/api/rentals/{theirs['id']}/payments", json={"method": "gcash", "mobile": MOBILE}).get_json()
        self.confirm(started["id"], started["demo_otp"], user="renter02")
        self.as_user("renter01")
        own = self.client.get("/api/payments?limit=100").get_json()
        self.assertEqual({p["customer_name"] for p in own}, {self.client.get("/api/me").get_json()["full_name"]})
        self.assertEqual(self.client.get("/api/payments/summary").status_code, 403)
        self.as_user("owner01")
        everything = self.client.get("/api/payments?limit=100")
        self.assertGreaterEqual(int(everything.headers["X-Total-Count"]), 2)
        total = sum(p["amount"] for p in everything.get_json() if p["status"] == "paid")
        summary = self.client.get("/api/payments/summary").get_json()
        self.assertAlmostEqual(summary["collected"], total, places=1)
        self.assertAlmostEqual(summary["gcash"] + summary["cash"], summary["collected"], places=1)
        self.assertEqual(self.client.get("/api/payments?status=pending").status_code, 400)
        self.as_user("driver01")
        self.assertEqual(self.client.get("/api/payments").status_code, 403)

    def test_vehicle_page_shows_collected_money_to_owner(self):
        rental = self.confirmed_booking()
        self.paid(rental)
        self.as_user("owner01")
        v = self.client.get("/api/vehicles").get_json()[0]
        self.assertIn("already paid", self.client.get(f"/q/{v['qr_token']}").get_data(as_text=True))


class TestPaymentPages(PayCase):
    def test_checkout_and_receipt_pages(self):
        rental = self.confirmed_booking()
        self.as_user("renter01")
        page = self.client.get(f"/pay/{rental['id']}")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Demo only", html)
        self.assertIn(f"{rental['total_price']:,.2f}", html)
        self.as_user("renter02")
        self.assertEqual(self.client.get(f"/pay/{rental['id']}").status_code, 403)
        self.as_user("owner01")
        self.assertEqual(self.client.get(f"/pay/{rental['id']}").status_code, 403)
        self.assertEqual(self.app.test_client().get(f"/pay/{rental['id']}").status_code, 302)
        self.assertEqual(self.client.get("/pay/99999").status_code, 403)
        self.as_user("renter01")
        self.assertEqual(self.client.get("/pay/99999").status_code, 404)

        payment = self.paid(rental)
        res = self.client.get(f"/pay/{rental['id']}")  # already paid: go to the receipt
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith(f"/receipt/{payment['id']}"))
        receipt = self.client.get(f"/receipt/{payment['id']}")
        self.assertEqual(receipt.status_code, 200)
        self.assertIn(payment["reference"], receipt.get_data(as_text=True))
        self.assertIn("Demo receipt", receipt.get_data(as_text=True))
        self.as_user("owner01")
        self.assertEqual(self.client.get(f"/receipt/{payment['id']}").status_code, 200)
        self.as_user("renter02")
        self.assertEqual(self.client.get(f"/receipt/{payment['id']}").status_code, 403)
        self.as_user("driver01")
        self.assertEqual(self.client.get(f"/receipt/{payment['id']}").status_code, 403)

    def test_closed_booking_has_no_checkout_and_failed_payments_have_no_receipt(self):
        pending = self.book(self.vehicle()).get_json()
        self.as_user("renter01")
        self.assertEqual(self.client.get(f"/pay/{pending['id']}").status_code, 409)  # pending: wait for the owner
        self.move(pending["id"], "rejected")
        self.as_user("renter01")
        self.assertEqual(self.client.get(f"/pay/{pending['id']}").status_code, 409)
        rental = self.confirmed_booking(user="renter02", start="2027-09-01", end="2027-09-01")
        started = self.start(rental, user="renter02", mobile="0917 000 0000").get_json()
        self.confirm(started["id"], started["demo_otp"], user="renter02")
        self.assertEqual(self.client.get(f"/receipt/{started['id']}").status_code, 403)

    def test_owner_payments_page_and_menu(self):
        self.as_user("owner01")
        html = self.client.get("/payments").get_data(as_text=True)
        self.assertIn("Demo only", html)
        self.assertIn('href="/payments"', html)
        self.as_user("renter01")
        self.assertEqual(self.client.get("/payments").status_code, 403)
        self.assertNotIn('href="/payments"', self.client.get("/rent").get_data(as_text=True))


class TestMobileNumber(unittest.TestCase):
    def test_formats(self):
        for raw in ("0917 123 4567", "+63 917 123 4567", "0917-123-4567", "09171234567"):
            self.assertEqual(normalize_mobile(raw), "09171234567")
        for bad in ("", None, "917123456", "0817 123 4567", "0917 123 456"):
            with self.assertRaises(ValidationError):
                normalize_mobile(bad)
