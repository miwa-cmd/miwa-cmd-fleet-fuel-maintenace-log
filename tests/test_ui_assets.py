"""The look of the app: every font file and icon the pages ask for exists, and each role has its own colour."""
import glob
import os
import re
import unittest

from tests.test_roles import RoleCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


class TestAssets(unittest.TestCase):
    def test_every_font_in_the_stylesheet_is_on_disk(self):
        css = read("static", "style.css")
        files = re.findall(r'url\("(fonts/[^"]+)"\)', css)
        self.assertGreaterEqual(len(files), 5)
        for name in files:
            self.assertTrue(os.path.exists(os.path.join(ROOT, "static", name)), name)

    def test_every_icon_used_exists_in_the_sprite(self):
        sprite = set(re.findall(r'<symbol id="i-([a-z0-9-]+)"', read("templates", "_icons.html")))
        used = set()
        for path in glob.glob(os.path.join(ROOT, "templates", "*.html")) + [os.path.join(ROOT, "static", "app.js")]:
            with open(path, encoding="utf-8") as handle:
                used |= set(re.findall(r'#i-([a-z0-9-]+)', handle.read()))
        # menu icons are named in base.html, role icons come from the role name
        used |= {"owner", "driver", "mechanic", "renter"}
        self.assertEqual(sorted(used - sprite), [])

    def test_each_role_has_its_own_line_colour(self):
        css = read("static", "style.css")
        colours = {role: re.search(rf"body\[data-role={role}\]\{{--line:(#[0-9a-f]{{6}})\}}", css).group(1)
                   for role in ("driver", "mechanic", "renter")}
        colours["owner"] = re.search(r"--line:(#[0-9a-f]{6});", css).group(1)
        self.assertEqual(len(set(colours.values())), 4)

    def test_line_colours_are_dark_enough_for_white_text(self):
        css = read("static", "style.css")
        colours = re.findall(r"--line:(#[0-9a-f]{6})", css)

        def luminance(hex_colour):
            channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

        self.assertEqual(len(colours), 4)
        for colour in colours:
            self.assertGreaterEqual(1.05 / (luminance(colour) + 0.05), 4.5, colour)


class TestShell(RoleCase):
    def test_each_role_gets_its_own_layout_and_colour(self):
        expected = {"owner01": ("owner", "layout-side", 'id="side"'), "driver01": ("driver", "layout-tabbar", 'class="tabbar"'),
                    "mechanic01": ("mechanic", "layout-board", 'class="appnav"'), "renter01": ("renter", "layout-top", 'class="appnav"')}
        for username, (role, layout, marker) in expected.items():
            self.as_user(username)
            html = self.client.get("/" if role != "renter" else "/rent").get_data(as_text=True)
            self.assertIn(f'data-role="{role}"', html, username)
            self.assertIn(layout, html, username)
            self.assertIn(marker, html, username)
            self.assertIn('id="logout"', html, username)
        self.as_user("driver01")
        self.assertNotIn('id="side"', self.client.get("/").get_data(as_text=True))  # a driver has no desktop side menu

    def test_signed_out_pages_have_no_menu(self):
        anon = self.app.test_client()
        for path in ("/login", "/register"):
            html = anon.get(path).get_data(as_text=True)
            self.assertNotIn('id="side"', html, path)
        self.assertIn('data-signed-in="0"', anon.get("/login").get_data(as_text=True))

    def test_login_offers_each_role_and_menu_groups_owner_pages(self):
        html = self.app.test_client().get("/login").get_data(as_text=True)
        for role in ("owner", "driver", "mechanic", "renter"):
            self.assertIn(f'data-role="{role}" data-user="{role}01"', html)
        self.as_user("owner01")
        menu = self.client.get("/").get_data(as_text=True)
        for group in ("Fleet", "Business", "Admin"):
            self.assertIn(f'<p class="nav-group">{group}</p>', menu)
        self.assertIn('data-badge="rentals"', menu)

    def test_phone_menu_and_toasts_exist_on_every_signed_in_page(self):
        self.as_user("owner01")
        for path in ("/", "/vehicles", "/fuel", "/maintenance", "/rentals", "/payments", "/users"):
            html = self.client.get(path).get_data(as_text=True)
            self.assertIn('id="nav-open"', html, path)
            self.assertIn('id="toasts"', html, path)


class TestCacheBusting(RoleCase):
    def test_static_links_change_with_the_file(self):
        html = self.app.test_client().get("/login").get_data(as_text=True)
        self.assertRegex(html, r'/static/style\.css\?v=\d+')
        self.assertRegex(html, r'/static/app\.js\?v=\d+')
        link = re.search(r'/static/style\.css\?v=\d+', html).group(0)
        self.assertEqual(self.app.test_client().get(link).status_code, 200)
