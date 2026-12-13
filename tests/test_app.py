import io
import os
import tempfile
import unittest
from datetime import date

from PIL import Image

from app import create_app
from models import Claim, ContactMessage, EmailLog, Item, Match, Notification, ReturnRequest, User, db
from services.seed import seed_demo_data


def make_test_image_bytes(color=(35, 95, 225)):
    img = Image.new("RGB", (200, 150), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    buf.seek(0)
    return buf


class ReFindEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.tmp_dir.name, "test_refind.db")
        upload_dir = os.path.join(self.tmp_dir.name, "uploads")
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
                "UPLOAD_FOLDER": upload_dir,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmp_dir.cleanup()

    def _register_and_login(self, name="Test User", email="test@student.edu", phone="9999999999", password="Password123"):
        res = self.client.post(
            "/register",
            data={
                "full_name": name,
                "email": email,
                "phone": phone,
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        return res

    def test_public_pages_render(self):
        for route in ["/", "/register", "/login", "/forgot-password", "/search", "/about", "/contact"]:
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, f"Route failed: {route}")

    def test_auth_report_ai_match_claim_and_admin_flow(self):
        # 1. User A reports a Found blue backpack with photo
        self._register_and_login("Finder User", "finder@student.edu")
        res = self.client.post(
            "/report/found",
            data={
                "title": "Blue College Backpack",
                "category": "Bags & Backpacks",
                "description": "Found blue waterproof backpack near library gate",
                "event_date": date.today().isoformat(),
                "location_name": "Central Library",
                "latitude": "28.6139",
                "longitude": "77.2090",
                "safe_contact_method": "Campus Security Desk",
                "contact_info": "Library Desk",
                "hidden_detail": "Secret blue key tag inside small zip pocket",
                "image": (make_test_image_bytes((35, 95, 225)), "blue_bag.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Blue College Backpack", res.data)

        # Logout User A
        self.client.get("/logout", follow_redirects=True)

        # 2. User B registers & reports a matching Lost blue backpack
        self._register_and_login("Owner User", "owner@student.edu")
        res = self.client.post(
            "/report/lost",
            data={
                "title": "Blue Backpack with Physics Notes",
                "category": "Bags & Backpacks",
                "description": "Lost my blue waterproof backpack at library",
                "event_date": date.today().isoformat(),
                "location_name": "Central Library 2nd Floor",
                "latitude": "28.6140",
                "longitude": "77.2091",
                "contact_info": "owner@student.edu",
                "image": (make_test_image_bytes((32, 92, 220)), "my_bag.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"AI Smart Match Score", res.data)
        self.assertIn(b"Image Similarity", res.data)

        with self.app.app_context():
            lost_item = Item.query.filter_by(report_type="lost").first()
            found_item = Item.query.filter_by(report_type="found").first()
            match = Match.query.filter_by(lost_item_id=lost_item.id, found_item_id=found_item.id).first()
            self.assertIsNotNone(match)
            self.assertGreaterEqual(match.overall_score, 80.0)
            self.assertGreaterEqual(match.image_score, 85.0)
            self.assertGreater(Notification.query.count(), 0)
            self.assertGreater(EmailLog.query.count(), 0)
            found_id = found_item.id
            lost_id = lost_item.id

        # 3. Verify AI Match REST API, Distance Calculation & Search API
        api_match = self.client.get(f"/api/items/{lost_id}/matches")
        self.assertEqual(api_match.status_code, 200)
        payload = api_match.get_json()
        self.assertEqual(len(payload["matches"]), 1)
        self.assertGreaterEqual(payload["matches"][0]["scores"]["overall_score"], 80.0)
        self.assertIsNotNone(payload["matches"][0]["distance_km"])
        self.assertIn(b"km away", res.data)

        # 4. Verify AI Classify Preview API
        cls_res = self.client.post(
            "/api/ai/classify",
            data={
                "title": "Leather Wallet",
                "description": "Brown wallet with cards",
                "image": (make_test_image_bytes((110, 62, 34)), "wallet.jpg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(cls_res.status_code, 200)
        self.assertEqual(cls_res.get_json()["suggested_category"], "Wallet & Cards")

        # 5. Verify hidden_detail is NOT leaked to non-owner, and test secure messaging
        found_view = self.client.get(f"/item/{found_id}")
        self.assertEqual(found_view.status_code, 200)
        self.assertNotIn(b"Secret blue key tag inside small zip pocket", found_view.data)

        msg_res = self.client.post(
            f"/item/{found_id}/message",
            data={"body": "Hi Finder, is the small zip pocket intact?"},
            follow_redirects=True,
        )
        self.assertEqual(msg_res.status_code, 200)
        self.assertIn(b"Hi Finder, is the small zip pocket intact?", msg_res.data)

        # Submit Claim on the Found item
        claim_res = self.client.post(
            f"/item/{found_id}/claim",
            data={
                "matched_item_id": str(lost_id),
                "proof_description": "Contains my Physics notebook inside front pocket.",
                "identifying_marks": "NASA pin on strap",
            },
            follow_redirects=True,
        )
        self.assertEqual(claim_res.status_code, 200)
        self.assertIn(b"Claim submitted", claim_res.data)

        # 6. Verify regular user is blocked from Admin routes, then login as Admin
        blocked = self.client.get("/admin", follow_redirects=True)
        self.assertEqual(blocked.status_code, 200)
        self.assertIn(b"Administrator access is required", blocked.data)

        with self.app.app_context():
            admin = User(full_name="Admin", email="admin@refind.edu", phone="000", is_admin=True)
            admin.set_password("AdminPass1")
            db.session.add(admin)
            db.session.commit()
            claim_id = Claim.query.first().id

        blocked_decision = self.client.post(
            f"/admin/claim/{claim_id}/decision",
            data={"decision": "approved"},
            follow_redirects=True,
        )
        self.assertIn(b"Administrator access is required", blocked_decision.data)

        self.client.get("/logout")
        self.client.post("/login", data={"email": "admin@refind.edu", "password": "AdminPass1"}, follow_redirects=True)
        adm_res = self.client.get("/admin")
        self.assertEqual(adm_res.status_code, 200)
        self.assertIn(b"ReFind Admin Dashboard", adm_res.data)
        self.assertIn(b"Secret blue key tag inside small zip pocket", adm_res.data)

        dec_res = self.client.post(
            f"/admin/claim/{claim_id}/decision",
            data={"decision": "approved", "admin_notes": "Notebook matched"},
            follow_redirects=True,
        )
        self.assertEqual(dec_res.status_code, 200)
        with self.app.app_context():
            c = db.session.get(Claim, claim_id)
            self.assertEqual(c.status, "approved")
            self.assertEqual(c.item.status, "Successfully Returned")
            self.assertIsNotNone(c.item.resolved_at)
            # Finder received +25 for found report + 50 for verified reunion = 75 pts
            finder = User.query.filter_by(email="finder@student.edu").first()
            self.assertEqual(finder.reward_points, 75)

        # 7. Verify QR code SVG, Heatmap, Leaderboard, and Admin User Role/Status toggles
        qr_res = self.client.get(f"/item/{found_id}/qr.svg")
        self.assertEqual(qr_res.status_code, 200)
        self.assertIn("image/svg+xml", qr_res.content_type)
        self.assertIn(b"<svg", qr_res.data)

        hm_res = self.client.get("/heatmap")
        self.assertEqual(hm_res.status_code, 200)
        self.assertIn(b"Lost-Item Location Heatmap", hm_res.data)
        self.assertIn(b"Central Library 2nd Floor", hm_res.data)

        lb_res = self.client.get("/leaderboard")
        self.assertEqual(lb_res.status_code, 200)
        self.assertIn(b"75 pts", lb_res.data)

        with self.app.app_context():
            finder_id = User.query.filter_by(email="finder@student.edu").first().id

        role_res = self.client.post(f"/admin/user/{finder_id}/toggle-admin", follow_redirects=True)
        self.assertEqual(role_res.status_code, 200)
        with self.app.app_context():
            self.assertTrue(db.session.get(User, finder_id).is_admin)

        # 8. Verify English & Telugu Language Switching
        te_res = self.client.get("/set-language/te", follow_redirects=True)
        self.assertEqual(te_res.status_code, 200)
        self.assertIn("హోమ్".encode("utf-8"), te_res.data)
        self.assertIn("లీడర్‌బోర్డ్".encode("utf-8"), te_res.data)

        en_res = self.client.get("/set-language/en", follow_redirects=True)
        self.assertEqual(en_res.status_code, 200)
        self.assertIn(b"Leaderboard", en_res.data)

    def test_seeded_demo_dashboard_search_contact_and_reset(self):
        with self.app.app_context():
            seed_demo_data(self.app.config["UPLOAD_FOLDER"])

        # Demo student login & dashboard
        res = self.client.post("/demo-login/student", follow_redirects=True)
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Aarav Sharma", res.data)

        # Search filters & JSON API
        search_res = self.client.get("/search?q=Backpack&type=lost&category=Bags+%26+Backpacks")
        self.assertEqual(search_res.status_code, 200)
        self.assertIn(b"Cobalt Blue Laptop Backpack", search_res.data)

        api_stats = self.client.get("/api/stats")
        self.assertEqual(api_stats.status_code, 200)
        self.assertGreaterEqual(api_stats.get_json()["total_users"], 4)

        # Contact submission
        contact_res = self.client.post(
            "/contact",
            data={
                "name": "Student Helper",
                "email": "helper@student.edu",
                "subject": "Question",
                "message": "Great platform!",
            },
            follow_redirects=True,
        )
        self.assertEqual(contact_res.status_code, 200)
        with self.app.app_context():
            self.assertEqual(ContactMessage.query.count(), 1)

        # Forgot password request + reset
        self.client.get("/logout")
        fp_res = self.client.post(
            "/forgot-password",
            data={"action": "request", "email": "aarav@student.edu"},
            follow_redirects=True,
        )
        self.assertEqual(fp_res.status_code, 200)
        with self.app.app_context():
            u = User.query.filter_by(email="aarav@student.edu").first()
            self.assertIsNotNone(u.reset_token)
            token = u.reset_token

        reset_res = self.client.post(
            "/forgot-password",
            data={
                "action": "reset",
                "token": token,
                "new_password": "NewPassword99",
                "confirm_password": "NewPassword99",
            },
            follow_redirects=True,
        )
        self.assertEqual(reset_res.status_code, 200)
        self.assertIn(b"Password updated", reset_res.data)

    def test_complete_collection_options_and_email_notifications(self):
        # 1. Sample Finder reports Found item with Option A (Direct Collection)
        self._register_and_login("Finder Sam", "sam@student.edu")
        self.client.post(
            "/report/found",
            data={
                "title": "Black Leather Wallet",
                "category": "Wallet & Cards",
                "description": "Found black leather wallet near main canteen",
                "event_date": date.today().isoformat(),
                "location_name": "Main Canteen",
                "latitude": "28.6150",
                "longitude": "77.2100",
                "return_option": "direct_collection",
                "safe_contact_method": "In-App Relay",
                "collection_location": "Main Gate Security Desk",
                "collection_datetime": "2026-12-15 03:00 PM",
                "return_instructions": "Meet near security desk after verification",
                "hidden_detail": "Has blue library card ending 4421",
                "image": (make_test_image_bytes((40, 40, 45)), "wallet_found.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.client.get("/logout")

        # 2. Sample Owner reports matching Lost item -> triggers Match Email with photo & return method
        self._register_and_login("Owner Maya", "maya@student.edu")
        self.client.post(
            "/report/lost",
            data={
                "title": "Black Leather Wallet with Library Card",
                "category": "Wallet & Cards",
                "description": "Lost my black leather wallet near canteen",
                "event_date": date.today().isoformat(),
                "location_name": "Main Canteen Entrance",
                "latitude": "28.6151",
                "longitude": "77.2101",
                "contact_info": "maya@student.edu",
                "image": (make_test_image_bytes((38, 38, 42)), "wallet_lost.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )

        with self.app.app_context():
            found_item = Item.query.filter_by(report_type="found").first()
            lost_item = Item.query.filter_by(report_type="lost").first()
            self.assertEqual(lost_item.status, "Possible Match Found")
            match_email = EmailLog.query.filter_by(recipient_email="maya@student.edu").first()
            self.assertIsNotNone(match_email)
            self.assertIn("Item Photograph:", match_email.body)
            self.assertIn("Option A", match_email.body)
            self.assertIn("Main Gate Security Desk", match_email.body)
            self.assertIn("2026-12-15 03:00 PM", match_email.body)
            found_id = found_item.id
            lost_id = lost_item.id

        # 3. Owner submits Return Request with hidden identifying details
        rr_res = self.client.post(
            f"/item/{found_id}/return-request",
            data={
                "lost_item_id": str(lost_id),
                "return_option": "delivery_courier",
                "hidden_identifying_details": "Blue library card ending 4421 and photo inside",
                "delivery_address": "Hostel B Room 204",
            },
            follow_redirects=True,
        )
        self.assertEqual(rr_res.status_code, 200)
        self.assertIn(b"Return Requested", rr_res.data)

        with self.app.app_context():
            rr = ReturnRequest.query.first()
            req_id = rr.id
            self.assertFalse(rr.ownership_verified)

        # 4. Unrelated third user cannot see hidden identifying details
        self.client.get("/logout")
        self._register_and_login("Stranger Bob", "bob@student.edu")
        stranger_view = self.client.get(f"/item/{found_id}")
        self.assertNotIn(b"Blue library card ending 4421 and photo inside", stranger_view.data)
        self.client.get("/logout")

        # 5. Cannot mark Successfully Returned before ownership verification
        self.client.post("/login", data={"email": "sam@student.edu", "password": "Password123"})
        blocked_ret = self.client.post(
            f"/return-request/{req_id}/status",
            data={"status": "Successfully Returned"},
            follow_redirects=True,
        )
        self.assertIn(b"Ownership must be verified", blocked_ret.data)

        # 6. Finder verifies ownership & tests Option A (Collection Scheduled), Option B (College Office), Option C (Dispatched -> Delivered -> Successfully Returned)
        acc_res = self.client.post(
            f"/return-request/{req_id}/accept",
            data={
                "return_option": "direct_collection",
                "collection_location": "Main Gate Security Desk",
                "collection_datetime": "2026-12-15 03:00 PM",
                "collection_instructions": "Show college ID at gate",
            },
            follow_redirects=True,
        )
        self.assertEqual(acc_res.status_code, 200)
        self.assertIn(b"Collection Scheduled", acc_res.data)

        # Option B update
        off_res = self.client.post(
            f"/return-request/{req_id}/status",
            data={"status": "Submitted to Lost and Found Office", "collection_location": "Block A Lost & Found Office"},
            follow_redirects=True,
        )
        self.assertIn(b"Submitted to Lost and Found Office", off_res.data)

        # Option C Dispatch -> Delivered -> Successfully Returned
        disp_res = self.client.post(
            f"/return-request/{req_id}/status",
            data={"status": "Dispatched", "courier_name": "Campus Courier", "tracking_reference": "TRK-9988"},
            follow_redirects=True,
        )
        self.assertIn(b"Dispatched", disp_res.data)

        self.client.get("/logout")
        self.client.post("/login", data={"email": "maya@student.edu", "password": "Password123"})
        deliv_res = self.client.post(
            f"/return-request/{req_id}/status",
            data={"status": "Delivered"},
            follow_redirects=True,
        )
        self.assertIn(b"Delivered", deliv_res.data)

        final_res = self.client.post(
            f"/return-request/{req_id}/status",
            data={"status": "Successfully Returned"},
            follow_redirects=True,
        )
        self.assertIn(b"Successfully Returned", final_res.data)

        # Check Dashboard shows Successfully Returned & EmailLog recorded lifecycle emails
        dash_res = self.client.get("/dashboard")
        self.assertIn(b"Successfully Returned", dash_res.data)

        with self.app.app_context():
            maya_emails = [e.subject for e in EmailLog.query.filter_by(recipient_email="maya@student.edu").all()]
            self.assertTrue(any("Possible Match Found" in s for s in maya_emails))
            self.assertTrue(any("Accepted Return Request" in s for s in maya_emails))
            self.assertTrue(any("Collection Appointment Confirmed" in s for s in maya_emails))
            self.assertTrue(any("Lost and Found Office" in s for s in maya_emails))
            self.assertTrue(any("Dispatched" in s for s in maya_emails))
            self.assertTrue(any("Delivered" in s for s in maya_emails))
            self.assertTrue(any("Successfully Returned" in s for s in maya_emails))
            sam = User.query.filter_by(email="sam@student.edu").first()
            self.assertEqual(sam.reward_points, 75)  # +25 found + 50 returned

    def test_finder_privacy_and_role_based_access(self):
        # 1. Person B (Finder) submits a found item WITHOUT sharing phone with owner
        self._register_and_login("Finder Priya", "priya.b@student.edu", phone="9000011111")
        self.client.post(
            "/report/found",
            data={
                "title": "Silver Laptop Charger",
                "category": "Electronics",
                "description": "Found MacBook USB-C charger in Lab 3",
                "event_date": date.today().isoformat(),
                "location_name": "Computer Lab 3",
                "latitude": "28.6155",
                "longitude": "77.2110",
                "finder_full_name": "Priya SecretFinder",
                "finder_email": "priya.private@refind.edu",
                "finder_phone": "+91-99887-76655",
                # share_phone_with_owner intentionally omitted (False)
                "return_option": "direct_collection",
                "safe_contact_method": "In-App Relay",
                "collection_location": "CS Block Reception",
                "collection_datetime": "2026-12-16 02:00 PM",
                "hidden_detail": "Small green tape wrapped near plug",
                "image": (make_test_image_bytes((200, 205, 210)), "charger.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        with self.app.app_context():
            found_id = Item.query.filter_by(report_type="found").first().id
        self.client.get("/logout")

        # 2. Anonymous visitor cannot see Finder details on /search, /item/<id>, or APIs
        for url in ["/search", f"/item/{found_id}", "/api/items", f"/api/items/{found_id}/matches"]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn(b"Priya SecretFinder", resp.data)
            self.assertNotIn(b"priya.private@refind.edu", resp.data)
            self.assertNotIn(b"+91-99887-76655", resp.data)

        # Unauthenticated finder-contact API redirects to login
        anon_api = self.client.get(f"/api/items/{found_id}/finder-contact")
        self.assertEqual(anon_api.status_code, 302)

        # 3. Unrelated registered user (Stranger Bob) is blocked (403) & sees zero private details
        self._register_and_login("Stranger Bob", "bob.stranger@student.edu")
        bob_detail = self.client.get(f"/item/{found_id}")
        self.assertNotIn(b"Priya SecretFinder", bob_detail.data)
        self.assertNotIn(b"priya.private@refind.edu", bob_detail.data)
        self.assertNotIn(b"+91-99887-76655", bob_detail.data)
        bob_api = self.client.get(f"/api/items/{found_id}/finder-contact")
        self.assertEqual(bob_api.status_code, 403)
        self.client.get("/logout")

        # 4. Person A (Owner Maya) submits lost report + Return Request -> STILL blocked before verification!
        self._register_and_login("Owner Maya", "maya.owner@student.edu")
        self.client.post(
            "/report/lost",
            data={
                "title": "Silver MacBook Charger",
                "category": "Electronics",
                "description": "Lost my laptop charger in Lab 3",
                "event_date": date.today().isoformat(),
                "location_name": "Computer Lab 3",
                "contact_info": "maya.owner@student.edu",
                "image": (make_test_image_bytes((198, 202, 208)), "my_charger.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.client.post(
            f"/item/{found_id}/return-request",
            data={
                "return_option": "direct_collection",
                "hidden_identifying_details": "Green electrical tape near plug",
            },
            follow_redirects=True,
        )
        # Before verification: Person A cannot see Finder details in page source, dashboard, or API
        pre_verify_detail = self.client.get(f"/item/{found_id}")
        self.assertNotIn(b"Priya SecretFinder", pre_verify_detail.data)
        self.assertNotIn(b"priya.private@refind.edu", pre_verify_detail.data)
        self.assertNotIn(b"+91-99887-76655", pre_verify_detail.data)
        pre_verify_api = self.client.get(f"/api/items/{found_id}/finder-contact")
        self.assertEqual(pre_verify_api.status_code, 403)
        self.client.get("/logout")

        # 5. Admin verifies & approves return request; Admin sees COMPLETE finder details (including phone)
        with self.app.app_context():
            admin = User(full_name="Super Admin", email="admin@refind.edu", phone="000", is_admin=True)
            admin.set_password("AdminPass1")
            db.session.add(admin)
            db.session.commit()
            req_id = ReturnRequest.query.first().id

        self.client.post("/login", data={"email": "admin@refind.edu", "password": "AdminPass1"})
        adm_dash = self.client.get("/admin")
        self.assertIn(b"Priya SecretFinder", adm_dash.data)
        self.assertIn(b"priya.private@refind.edu", adm_dash.data)
        self.assertIn(b"+91-99887-76655", adm_dash.data)
        self.assertIn(b"maya.owner@student.edu", adm_dash.data)

        adm_api = self.client.get(f"/api/items/{found_id}/finder-contact")
        self.assertEqual(adm_api.status_code, 200)
        self.assertEqual(adm_api.get_json()["finder_contact"]["phone"], "+91-99887-76655")

        self.client.post(
            f"/return-request/{req_id}/accept",
            data={
                "return_option": "direct_collection",
                "collection_location": "CS Block Reception",
                "collection_datetime": "2026-12-16 02:00 PM",
            },
            follow_redirects=True,
        )
        self.client.get("/logout")

        # 6. Now verified Owner Maya sees Finder name & email, but NOT phone (since share_phone_with_owner=False)
        self.client.post("/login", data={"email": "maya.owner@student.edu", "password": "Password123"})
        maya_api = self.client.get(f"/api/items/{found_id}/finder-contact")
        self.assertEqual(maya_api.status_code, 200)
        fc_json = maya_api.get_json()["finder_contact"]
        self.assertEqual(fc_json["full_name"], "Priya SecretFinder")
        self.assertEqual(fc_json["email"], "priya.private@refind.edu")
        self.assertIsNone(fc_json["phone"])

        maya_dash = self.client.get("/dashboard")
        self.assertIn(b"Priya SecretFinder", maya_dash.data)
        self.assertIn(b"priya.private@refind.edu", maya_dash.data)
        self.assertIn(b"CS Block Reception", maya_dash.data)
        self.assertNotIn(b"+91-99887-76655", maya_dash.data)

    def test_mark_as_found_delete_and_resolved_history(self):
        # 1. Finder posts found headphones, Owner posts lost headphones -> match + return request created
        self._register_and_login("Finder Leo", "leo@student.edu")
        self.client.post(
            "/report/found",
            data={
                "title": "Black Over-Ear Headphones",
                "category": "Electronics",
                "description": "Found black wireless headphones in Auditorium",
                "event_date": date.today().isoformat(),
                "location_name": "Main Auditorium",
                "contact_info": "leo@student.edu",
                "image": (make_test_image_bytes((30, 30, 35)), "headphones_found.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        with self.app.app_context():
            found_id = Item.query.filter_by(report_type="found").first().id
            leo_id = User.query.filter_by(email="leo@student.edu").first().id
        self.client.get("/logout")

        self._register_and_login("Owner Nina", "nina@student.edu")
        self.client.post(
            "/report/lost",
            data={
                "title": "Black Over-Ear Wireless Headphones",
                "category": "Electronics",
                "description": "Lost black headphones in Main Auditorium",
                "event_date": date.today().isoformat(),
                "location_name": "Main Auditorium",
                "contact_info": "nina@student.edu",
                "image": (make_test_image_bytes((32, 32, 36)), "headphones_lost.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        with self.app.app_context():
            lost_id = Item.query.filter_by(report_type="lost").first().id

        self.client.post(
            f"/item/{found_id}/return-request",
            data={
                "lost_item_id": str(lost_id),
                "return_option": "direct_collection",
                "hidden_identifying_details": "Red sticker on left earcup",
            },
            follow_redirects=True,
        )
        self.client.get("/logout")

        # 2. Unauthorized user cannot Mark as Found or Delete someone else's report (403)
        self._register_and_login("Intruder Eve", "eve@student.edu")
        self.assertEqual(self.client.post(f"/item/{lost_id}/mark-found").status_code, 403)
        self.assertEqual(self.client.post(f"/item/{lost_id}/delete").status_code, 403)
        self.client.get("/logout")

        # 3. Owner Nina marks lost item as Found by Owner
        self.client.post("/login", data={"email": "nina@student.edu", "password": "Password123"})
        mf_res = self.client.post(f"/item/{lost_id}/mark-found", follow_redirects=True)
        self.assertEqual(mf_res.status_code, 200)
        self.assertIn(b"Found by Owner", mf_res.data)

        # Removed from active search & API & AI matching
        search_res = self.client.get("/search?q=Over-Ear+Wireless")
        self.assertNotIn(b"Black Over-Ear Wireless Headphones", search_res.data)
        api_items = self.client.get("/api/items?q=Over-Ear+Wireless").get_json()
        self.assertEqual(api_items["count"], 0)
        api_matches = self.client.get(f"/api/items/{lost_id}/matches").get_json()
        self.assertEqual(len(api_matches["matches"]), 0)

        # Dashboard shows it under Resolved Reports
        dash_res = self.client.get("/dashboard")
        self.assertIn(b"Resolved Reports (1)", dash_res.data)
        self.assertIn(b"Found by Owner", dash_res.data)

        with self.app.app_context():
            lost_item = db.session.get(Item, lost_id)
            self.assertEqual(lost_item.status, "Found by Owner")
            self.assertIsNotNone(lost_item.resolved_at)
            rr = ReturnRequest.query.first()
            self.assertEqual(rr.status, "Cancelled")
            leo_notifs = Notification.query.filter_by(user_id=leo_id).all()
            self.assertTrue(any("Found by Owner" in n.title for n in leo_notifs))
            leo_emails = EmailLog.query.filter_by(recipient_email="leo@student.edu").all()
            self.assertTrue(any("Found by Owner" in e.subject for e in leo_emails))

        # 4. Owner posts another lost item and deletes it -> soft-deleted, hidden from search, audit preserved
        self.client.post(
            "/report/lost",
            data={
                "title": "Blue Umbrella",
                "category": "Accessories & Eyewear",
                "description": "Left blue umbrella in bus",
                "event_date": date.today().isoformat(),
                "location_name": "Bus Stop",
                "contact_info": "nina@student.edu",
            },
            follow_redirects=True,
        )
        with self.app.app_context():
            umb_id = Item.query.filter_by(title="Blue Umbrella").first().id

        del_res = self.client.post(f"/item/{umb_id}/delete", follow_redirects=True)
        self.assertEqual(del_res.status_code, 200)
        self.assertNotIn(b"Blue Umbrella", self.client.get("/search?q=Umbrella").data)

        with self.app.app_context():
            umb = db.session.get(Item, umb_id)
            self.assertIsNotNone(umb)  # Preserved for audit history
            self.assertTrue(umb.is_deleted)
            self.assertEqual(umb.status, "Deleted by Owner")


if __name__ == "__main__":
    unittest.main()
