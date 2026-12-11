from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestSchoolDashboardUI(HttpCase):

    def test_dashboard_renders(self):
        """The OWL dashboard loads, lists sections and reacts to the period filter."""
        klass = self.env.ref('ideal_school_management.class_6')
        section = self.env['ism.section'].create({'name': 'UI', 'class_id': klass.id})
        self.env['ism.student'].create({'name': 'UI Student', 'class_id': klass.id, 'section_id': section.id})
        action = self.env.ref('ideal_school_management.action_ism_dashboard')
        code = """
            const wait = (sel) => new Promise((resolve, reject) => {
                let n = 0;
                const t = setInterval(() => {
                    const el = document.querySelector(sel);
                    if (el) { clearInterval(t); resolve(el); }
                    if (++n > 100) { clearInterval(t); reject(new Error('missing ' + sel)); }
                }, 100);
            });
            (async () => {
                await wait('.ism-kpi');
                if (!document.body.innerText.includes('Class Six - UI')) {
                    throw new Error('section row missing');
                }
                const month = [...document.querySelectorAll('.ism-periods button')].find(b => b.innerText.trim() === 'This Month');
                month.click();
                await new Promise(r => setTimeout(r, 1000));
                if (!document.querySelector('.ism-kpi').innerText.includes('Students')) {
                    throw new Error('dashboard lost its cards');
                }
                if (!month.classList.contains('btn-primary')) {
                    throw new Error('period filter did not apply');
                }
                console.log('test successful');
            })().catch(e => console.error(e.message));
        """
        self.browser_js('/odoo/action-%s' % action.id, code, login='admin', timeout=120)
