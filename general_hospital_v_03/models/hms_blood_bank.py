from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hms_common import BLOOD_GROUPS

COMPONENTS = [
    ('whole', 'Whole Blood'),
    ('prbc', 'Packed Red Cells'),
    ('ffp', 'Fresh Frozen Plasma'),
    ('platelet', 'Platelet Concentrate'),
    ('cryo', 'Cryoprecipitate'),
]
COMPONENT_SHELF_DAYS = {'whole': 35, 'prbc': 42, 'ffp': 365, 'platelet': 5, 'cryo': 365}


class HmsBloodDonor(models.Model):
    _name = 'hms.blood.donor'
    _description = 'Blood Donor'
    _inherit = ['mail.thread']
    _order = 'name'

    name = fields.Char(required=True)
    code = fields.Char(readonly=True, copy=False, default='New')
    mobile = fields.Char()
    blood_group = fields.Selection(BLOOD_GROUPS, required=True)
    gender = fields.Selection([('male', 'Male'), ('female', 'Female')], default='male')
    date_of_birth = fields.Date()
    address = fields.Char()
    patient_id = fields.Many2one('hms.patient', help='If the donor is also a registered patient.')
    donor_type = fields.Selection([('voluntary', 'Voluntary'), ('replacement', 'Replacement / Relative'),
                                   ('paid', 'Professional')], default='voluntary')
    donation_ids = fields.One2many('hms.blood.donation', 'donor_id')
    last_donation_date = fields.Date(compute='_compute_last')
    next_eligible_date = fields.Date(compute='_compute_last')
    donation_count = fields.Integer(compute='_compute_last')
    active = fields.Boolean(default=True)

    @api.depends('donation_ids.state', 'donation_ids.collection_datetime')
    def _compute_last(self):
        for donor in self:
            done = donor.donation_ids.filtered(lambda d: d.state in ('collected', 'tested', 'stocked'))
            donor.donation_count = len(done)
            last = max(done.mapped('collection_datetime'), default=False)
            donor.last_donation_date = last.date() if last else False
            donor.next_eligible_date = (last.date() + relativedelta(months=4 if donor.gender == 'male' else 6)) \
                if last else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', 'New') == 'New':
                vals['code'] = self.env['ir.sequence'].next_by_code('hms.blood.donor') or 'New'
        return super().create(vals_list)


class HmsBloodDonation(models.Model):
    """Donor screening -> collection -> infection screening -> stock."""
    _name = 'hms.blood.donation'
    _description = 'Blood Donation / Collection'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(readonly=True, copy=False, default='New')
    donor_id = fields.Many2one('hms.blood.donor', required=True, tracking=True)
    blood_group = fields.Selection(related='donor_id.blood_group', store=True)
    request_id = fields.Many2one('hms.blood.request', string='For Patient Request',
                                 help='Replacement donation for this request.')
    # screening
    weight = fields.Float(string='Weight (kg)')
    hemoglobin = fields.Float(string='Hb (g/dL)')
    bp = fields.Char(string='BP')
    pulse = fields.Integer()
    temperature = fields.Float()
    screening_ok = fields.Boolean(string='Fit to Donate')
    deferral_reason = fields.Char()
    # collection
    collection_datetime = fields.Datetime()
    bag_no = fields.Char(copy=False)
    bag_type = fields.Selection([('single', 'Single'), ('double', 'Double'), ('triple', 'Triple')], default='single')
    volume_ml = fields.Integer(default=450)
    collected_by = fields.Many2one('res.users')
    adverse_reaction = fields.Char()
    # infection screening (TTI)
    test_hiv = fields.Selection([('neg', 'Non-reactive'), ('pos', 'Reactive')], string='HIV')
    test_hbsag = fields.Selection([('neg', 'Non-reactive'), ('pos', 'Reactive')], string='HBsAg')
    test_hcv = fields.Selection([('neg', 'Non-reactive'), ('pos', 'Reactive')], string='HCV')
    test_vdrl = fields.Selection([('neg', 'Non-reactive'), ('pos', 'Reactive')], string='Syphilis')
    test_malaria = fields.Selection([('neg', 'Negative'), ('pos', 'Positive')], string='Malaria')
    component_ids = fields.Many2many('hms.blood.component.choice', string='Prepare Components')
    bag_ids = fields.One2many('hms.blood.bag', 'donation_id', string='Bags')
    state = fields.Selection([('draft', 'Registered'), ('screened', 'Screened'), ('deferred', 'Deferred'),
                              ('collected', 'Collected'), ('tested', 'Tested'), ('stocked', 'In Stock'),
                              ('discarded', 'Discarded')], default='draft', tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.blood.donation') or 'New'
        return super().create(vals_list)

    def action_screen(self):
        for don in self:
            if don.donor_id.next_eligible_date and don.donor_id.next_eligible_date > fields.Date.context_today(self):
                raise UserError(_('Donor is eligible again from %s.', don.donor_id.next_eligible_date))
            fit = don.weight >= 45 and don.hemoglobin >= 12.5
            if don.screening_ok and not fit:
                raise UserError(_('Weight must be at least 45 kg and Hb at least 12.5 g/dL.'))
            don.state = 'screened' if don.screening_ok else 'deferred'
        return True

    def action_collect(self):
        for don in self:
            if don.state != 'screened':
                raise UserError(_('Screen the donor first.'))
            if not don.bag_no:
                raise UserError(_('Enter the blood bag number.'))
            don.write({'state': 'collected', 'collection_datetime': don.collection_datetime or fields.Datetime.now(),
                       'collected_by': self.env.user.id})
        return True

    def action_record_tests(self):
        for don in self:
            tests = [don.test_hiv, don.test_hbsag, don.test_hcv, don.test_vdrl, don.test_malaria]
            if not all(tests):
                raise UserError(_('Enter all infection screening results.'))
            if 'pos' in tests:
                don.state = 'discarded'
                don.message_post(body=_('Reactive screening result: bag discarded and donor to be counselled.'))
                continue
            don.state = 'tested'
        return True

    def action_stock(self):
        Bag = self.env['hms.blood.bag']
        for don in self:
            if don.state != 'tested':
                raise UserError(_('Screening tests must be completed and non-reactive.'))
            components = don.component_ids.mapped('code') or ['whole']
            collected = don.collection_datetime or fields.Datetime.now()
            for comp in components:
                Bag.create({
                    'name': f"{don.bag_no}-{comp.upper()}" if len(components) > 1 else don.bag_no,
                    'donation_id': don.id, 'blood_group': don.blood_group, 'component': comp,
                    'collection_date': collected.date(),
                    'expiry_date': collected.date() + timedelta(days=COMPONENT_SHELF_DAYS.get(comp, 35)),
                })
            don.state = 'stocked'
        return True


class HmsBloodComponentChoice(models.Model):
    _name = 'hms.blood.component.choice'
    _description = 'Blood Component'

    name = fields.Char(required=True)
    code = fields.Selection(COMPONENTS, required=True)
    product_id = fields.Many2one('product.product', string='Charge Item')


class HmsBloodBag(models.Model):
    _name = 'hms.blood.bag'
    _description = 'Blood Bag (Stock Unit)'
    _order = 'expiry_date, id'

    name = fields.Char(string='Bag No', required=True)
    donation_id = fields.Many2one('hms.blood.donation', ondelete='restrict')
    blood_group = fields.Selection(BLOOD_GROUPS, required=True, index=True)
    component = fields.Selection(COMPONENTS, required=True, default='whole', index=True)
    collection_date = fields.Date()
    expiry_date = fields.Date(required=True)
    request_id = fields.Many2one('hms.blood.request', string='Issued For', copy=False)
    issued_datetime = fields.Datetime(copy=False)
    state = fields.Selection([('available', 'Available'), ('reserved', 'Reserved / Crossmatched'),
                              ('issued', 'Issued'), ('expired', 'Expired'), ('discarded', 'Discarded')],
                             default='available', required=True, index=True)
    is_expired = fields.Boolean(compute='_compute_expired')

    _name_uniq = models.Constraint('UNIQUE(name)', 'Bag number must be unique.')

    def _compute_expired(self):
        today = fields.Date.context_today(self)
        for bag in self:
            bag.is_expired = bag.expiry_date and bag.expiry_date < today

    @api.model
    def _cron_expire_bags(self):
        self.search([('state', 'in', ('available', 'reserved')),
                     ('expiry_date', '<', fields.Date.context_today(self))]).write({'state': 'expired'})


class HmsBloodRequest(models.Model):
    _name = 'hms.blood.request'
    _description = 'Blood Request / Issue'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(readonly=True, copy=False, default='New')
    patient_id = fields.Many2one('hms.patient', required=True, tracking=True)
    admission_id = fields.Many2one('hms.admission', domain="[('patient_id', '=', patient_id), "
                                                           "('state', 'in', ('admitted', 'billing'))]")
    doctor_id = fields.Many2one('hms.doctor', string='Requested By')
    blood_group = fields.Selection(BLOOD_GROUPS, required=True)
    component = fields.Selection(COMPONENTS, required=True, default='whole')
    units = fields.Integer(default=1, required=True)
    urgency = fields.Selection([('routine', 'Routine'), ('urgent', 'Urgent'), ('emergency', 'Emergency')],
                               default='routine')
    indication = fields.Char()
    bag_ids = fields.One2many('hms.blood.bag', 'request_id', string='Bags')
    crossmatch_ok = fields.Boolean(string='Crossmatch Compatible')
    crossmatched_by = fields.Many2one('res.users', copy=False)
    charge_product_id = fields.Many2one('product.product', string='Charge Item')
    bill_id = fields.Many2one('hms.bill', readonly=True, copy=False)
    state = fields.Selection([('draft', 'Requested'), ('reserved', 'Crossmatched'), ('issued', 'Issued'),
                              ('cancelled', 'Cancelled')], default='draft', tracking=True)

    COMPATIBLE = {
        'o-': ['o-'], 'o+': ['o+', 'o-'], 'a-': ['a-', 'o-'], 'a+': ['a+', 'a-', 'o+', 'o-'],
        'b-': ['b-', 'o-'], 'b+': ['b+', 'b-', 'o+', 'o-'], 'ab-': ['ab-', 'a-', 'b-', 'o-'],
        'ab+': ['ab+', 'ab-', 'a+', 'a-', 'b+', 'b-', 'o+', 'o-'],
    }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.blood.request') or 'New'
        return super().create(vals_list)

    @api.onchange('patient_id')
    def _onchange_patient(self):
        if self.patient_id.blood_group:
            self.blood_group = self.patient_id.blood_group
        self.admission_id = self.patient_id.current_admission_id

    def action_reserve(self):
        Bag = self.env['hms.blood.bag']
        for req in self:
            if not req.crossmatch_ok:
                raise UserError(_('Record a compatible crossmatch first.'))
            groups = self.COMPATIBLE.get(req.blood_group, [req.blood_group])
            bags = Bag.search([('state', '=', 'available'), ('component', '=', req.component),
                               ('blood_group', 'in', groups),
                               ('expiry_date', '>=', fields.Date.context_today(self))],
                              order='expiry_date')
            # exact group first, then compatible, earliest expiry first
            bags = (bags.filtered(lambda b: b.blood_group == req.blood_group) |
                    bags.filtered(lambda b: b.blood_group != req.blood_group))[:req.units]
            if len(bags) < req.units:
                raise UserError(_('Only %(n)s compatible %(c)s bag(s) in stock.', n=len(bags),
                                  c=dict(COMPONENTS)[req.component]))
            bags.write({'state': 'reserved', 'request_id': req.id})
            req.write({'state': 'reserved', 'crossmatched_by': self.env.user.id})
        return True

    def action_issue(self):
        for req in self:
            if req.state != 'reserved':
                raise UserError(_('Crossmatch / reserve bags first.'))
            product = req.charge_product_id or self.env['hms.blood.component.choice'].search(
                [('code', '=', req.component)], limit=1).product_id
            req.bag_ids.write({'state': 'issued', 'issued_datetime': fields.Datetime.now()})
            if product:
                if req.admission_id and req.admission_id.state in ('admitted', 'billing'):
                    self.env['hms.admission.charge'].create({
                        'admission_id': req.admission_id.id, 'product_id': product.id,
                        'quantity': len(req.bag_ids), 'source': 'blood', 'category': 'blood',
                        'note': ', '.join(req.bag_ids.mapped('name')),
                    })
                else:
                    bill = self.env['hms.bill'].create({
                        'bill_type': 'blood', 'patient_id': req.patient_id.id, 'referred_by_id': req.doctor_id.id,
                        'line_ids': [(0, 0, {'product_id': product.id, 'quantity': len(req.bag_ids),
                                             'category': 'blood',
                                             'name': _('%(p)s (%(b)s)', p=product.display_name,
                                                       b=', '.join(req.bag_ids.mapped('name')))})],
                    })
                    req.bill_id = bill
            req.state = 'issued'
        return True

    def action_cancel(self):
        for req in self:
            if req.state == 'issued':
                raise UserError(_('Issued blood cannot be cancelled.'))
            req.bag_ids.write({'state': 'available', 'request_id': False})
            req.state = 'cancelled'
        return True
