from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'hms')
class TestHmsUi(HttpCase):
    """Open the hospital screens in a real browser: fails on any JS / OWL error."""

    def _open(self, xmlid, ready):
        action = self.env.ref(xmlid)
        self.browser_js(f'/odoo/action-{action.id}', "console.log('test successful')", ready,
                        login='admin', timeout=120)

    def test_dashboard(self):
        self._open('general_hospital_v_03.action_hms_dashboard', "!!document.querySelector('.o_hms_kpis')")

    def test_pharmacy_pos(self):
        self._open('general_hospital_v_03.action_hms_pharmacy_pos', "!!document.querySelector('.o_hms_pos_products')")

    def test_bed_board_admission_settings(self):
        self._open('general_hospital_v_03.action_hms_bed_board', "!!document.querySelector('.o_kanban_view')")
        self._open('general_hospital_v_03.action_hms_admission', "!!document.querySelector('.o_list_view')")
        self._open('general_hospital_v_03.action_hms_settings', "!!document.querySelector('.o_setting_container')")

    def test_ambulance_screens(self):
        self._open('general_hospital_v_03.action_hms_ambulance_tracking', "!!document.querySelector('.o_hms_amb_board')")
        self._open('general_hospital_v_03.action_hms_ambulance_driver', "!!document.querySelector('.o_kanban_view')")
        self._open('general_hospital_v_03.action_hms_ambulance_trip', "!!document.querySelector('.o_list_view')")

    def test_chatter_toggle(self):
        """itl_hide_and_show_chatter: hidden on open, Show Chatter shows it, Hide hides it again."""
        patient = self.env['hms.patient'].create({'name': 'Chatter Test'})
        self.browser_js(
            f'/odoo/action-general_hospital_v_03.action_hms_patient/{patient.id}',
            "const chatter = () => document.querySelector('.o-mail-Form-chatter');"
            "const visible = (el) => el && getComputedStyle(el).display !== 'none';"
            "if (visible(chatter())) { console.error('chatter should be hidden on open'); }"
            "else { document.querySelector('.o_itl_show_chatter').click();"
            "  setTimeout(() => {"
            "    if (!visible(chatter())) { console.error('Show Chatter did not show it'); return; }"
            "    document.querySelector('.o_itl_hide_chatter').click();"
            "    setTimeout(() => visible(chatter()) ? console.error('Hide did not hide it')"
            "                                       : console.log('test successful'), 300);"
            "  }, 1000); }",
            "!!document.querySelector('.o-mail-Form-chatter .o-mail-Chatter-topbar')", login='admin', timeout=120)

    def test_app_launcher(self):
        """/odoo opens the full-screen app grid with the Hospital icon; the apps button toggles it."""
        self.browser_js(
            '/odoo',
            "const app = document.querySelector('.o_hms_launcher_app[data-menu-xmlid=\"general_hospital_v_03.menu_hms_root\"]');"
            "if (!app || !app.querySelector('img')) { console.error('hospital app tile with icon missing'); }"
            "else { app.click();"
            "  setTimeout(() => {"
            "    if (document.querySelector('.o_hms_launcher')) { console.error('launcher did not close'); return; }"
            "    document.querySelector('.o_hms_apps_btn').click();"
            "    setTimeout(() => document.querySelector('.o_hms_launcher') ? console.log('test successful')"
            "                                                            : console.error('apps button did not open launcher'), 300);"
            "  }, 1500); }",
            "!!document.querySelector('.o_hms_launcher_grid')", login='admin', timeout=120)
