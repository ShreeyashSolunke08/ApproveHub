import unittest
import os
from app import create_app
from backend.models import db, User, Institution, Document, ApprovalStep


class TestNodalAndApprovals(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.app_context = self.app.app_context()
        self.app_context.push()

    def tearDown(self):
        self.app_context.pop()

    def test_homepage_console_tabs_and_structure(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        for panel_id in ["tabContentLogin", "tabContentDemo", "tabContentVerify", "tabContentQr"]:
            self.assertIn(f'id="{panel_id}"', html)

    def test_nodal_isolation_and_signup_by_node_code(self):
        suffix = os.urandom(3).hex().upper()
        inst_code = f"ND{suffix}"
        admin_email = f"admin_{suffix.lower()}@node.edu"

        # 1. Create a brand new institutional node
        res_create = self.client.post("/institution/create", data={
            "institution_name": f"Test College {suffix}",
            "institution_code": inst_code,
            "org_type": "university",
            "department": "Computer Science",
            "admin_name": "Node Admin",
            "admin_email": admin_email,
            "admin_password": "password123"
        }, follow_redirects=True)
        self.assertEqual(res_create.status_code, 200)

        new_inst = Institution.query.filter_by(code=inst_code).first()
        self.assertIsNotNone(new_inst)
        self.assertTrue(new_inst.node_uid and new_inst.node_uid.startswith("NODE-"))
        self.assertEqual(new_inst.org_type, "university")
        self.assertIn(new_inst.name, res_create.get_data(as_text=True))
        self.assertIn(new_inst.node_uid, res_create.get_data(as_text=True))

        # 2. Verify admin settings reflects the NEW node, not VIT Pune
        res_settings = self.client.get("/admin/settings")
        self.assertEqual(res_settings.status_code, 200)
        self.assertIn(new_inst.name, res_settings.get_data(as_text=True))

        # 3. Verify admin people only shows users from this node (1 user)
        res_people = self.client.get("/admin/people")
        self.assertEqual(res_people.status_code, 200)
        people_html = res_people.get_data(as_text=True)
        self.assertIn(admin_email, people_html)
        self.assertNotIn("shreeyash@vit.edu", people_html)

        self.client.get("/logout")

        # 4. Sign up a new user using the institutional node invite code
        student_email = f"stu_{suffix.lower()}@node.edu"
        res_reg = self.client.post("/register", data={
            "name": "Node Student",
            "email": student_email,
            "password": "password123",
            "role": "applicant",
            "department": "Computer Science",
            "designation": "Student",
            "node_code": new_inst.invite_code
        }, follow_redirects=False)
        self.assertIn(res_reg.status_code, (302, 200))

        created_user = User.query.filter_by(email=student_email).first()
        self.assertIsNotNone(created_user)
        self.assertEqual(created_user.institution_id, new_inst.id)
        self.assertTrue(created_user.user_uid and created_user.user_uid.startswith("USR-"))

        # 5. Missing or invalid node code should be rejected on register
        self.client.get("/logout")
        res_missing = self.client.post("/register", data={
            "name": "Missing Node User",
            "email": f"missing_{suffix.lower()}@node.edu",
            "password": "password123",
            "role": "applicant"
        })
        self.assertEqual(res_missing.status_code, 200)
        self.assertIn("required", res_missing.get_data(as_text=True).lower())

        res_bad = self.client.post("/register", data={
            "name": "Bad Node User",
            "email": f"bad_{suffix.lower()}@node.edu",
            "password": "password123",
            "role": "applicant",
            "node_code": "NONEXISTENT-9999"
        })
        self.assertEqual(res_bad.status_code, 200)
        self.assertIn("not found", res_bad.get_data(as_text=True).lower())

        # 6. Registered user cannot switch institutions via /institution/join
        self.client.post("/login", data={"email": student_email, "password": "password123"})
        res_switch = self.client.post("/institution/join", data={"code": "VITP-2026"}, follow_redirects=True)
        self.assertEqual(res_switch.status_code, 200)
        db.session.refresh(created_user)
        self.assertEqual(created_user.institution_id, new_inst.id)

    def test_mobile_logout_and_responsive_assets(self):
        res_login = self.client.get("/demo-login/shreeyash@vit.edu", follow_redirects=True)
        self.assertEqual(res_login.status_code, 200)
        html = res_login.get_data(as_text=True)
        self.assertIn('href="/logout"', html)
        res_profile = self.client.get("/profile")
        self.assertEqual(res_profile.status_code, 200)
        self.assertIn("Log Out", res_profile.get_data(as_text=True))

    def test_approver_approved_documents_tab(self):
        # Log in as Prof. Meera Kulkarni who has approved step(s) in fixtures
        res_login = self.client.get("/demo-login/prof.kulkarni@vit.edu", follow_redirects=True)
        self.assertEqual(res_login.status_code, 200)

        res_approved = self.client.get("/approver/approved")
        self.assertEqual(res_approved.status_code, 200)
        html = res_approved.get_data(as_text=True)
        self.assertIn("Approved Documents", html)
        self.assertIn("Bonafide Certificate Request", html)
        self.assertIn("View Details", html)


if __name__ == "__main__":
    unittest.main()
