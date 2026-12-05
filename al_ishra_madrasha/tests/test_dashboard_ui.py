from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestMadrashaDashboardUI(HttpCase):

    def test_dashboard_renders(self):
        """The OWL dashboard loads, shows KPI cards and reacts to the period filter."""
        stype = self.env.ref('al_ishra_madrasha.student_type_kitab')
        klass = self.env['madrasha.class'].create({'name': 'UI Test Class', 'student_type_id': stype.id})
        self.env['madrasha.student'].create({'name': 'UI Student', 'class_id': klass.id})
        self.env['madrasha.attendance.sheet'].create({'class_id': klass.id})
        action = self.env.ref('al_ishra_madrasha.action_madrasha_dashboard')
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
                await wait('.aim-kpi');
                if (!document.body.innerText.includes('UI Test Class')) {
                    throw new Error('class row missing');
                }
                const week = [...document.querySelectorAll('.aim-periods button')].find(b => b.innerText.trim() === 'This Week');
                week.click();
                await wait('.aim-range');
                await new Promise(r => setTimeout(r, 800));
                if (!document.querySelector('.aim-range').innerText.includes('This Week')) {
                    throw new Error('period filter did not apply');
                }
                console.log('test successful');
            })().catch(e => console.error(e.message));
        """
        self.browser_js('/odoo/action-%s' % action.id, code, login='admin', timeout=120)
