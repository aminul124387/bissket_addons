import math

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .hms_common import WARD_TYPES, ward_category


class HmsWard(models.Model):
    _name = 'hms.ward'
    _description = 'Ward / Cabin Block / ICU / CCU'
    _order = 'sequence, name'

    name = fields.Char(required=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    ward_type = fields.Selection(WARD_TYPES, required=True, default='general')
    floor = fields.Char()
    gender = fields.Selection([('any', 'Any'), ('male', 'Male'), ('female', 'Female'), ('child', 'Child')],
                              default='any')
    department_id = fields.Many2one('hms.department')
    nurse_station = fields.Char()
    bed_ids = fields.One2many('hms.bed', 'ward_id', string='Beds / Cabins')
    bed_count = fields.Integer(compute='_compute_occupancy')
    occupied_count = fields.Integer(compute='_compute_occupancy')
    available_count = fields.Integer(compute='_compute_occupancy')
    occupancy_rate = fields.Float(compute='_compute_occupancy')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    color = fields.Integer()

    @api.depends('bed_ids.state')
    def _compute_occupancy(self):
        for ward in self:
            beds = ward.bed_ids.filtered('active')
            ward.bed_count = len(beds)
            ward.occupied_count = len(beds.filtered(lambda b: b.state == 'occupied'))
            ward.available_count = len(beds.filtered(lambda b: b.state == 'available'))
            ward.occupancy_rate = (ward.occupied_count * 100.0 / ward.bed_count) if ward.bed_count else 0.0

    def action_view_beds(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'hms.bed',
                'view_mode': 'kanban,list,form', 'domain': [('ward_id', '=', self.id)],
                'context': {'default_ward_id': self.id}}


class HmsBed(models.Model):
    _name = 'hms.bed'
    _description = 'Bed / Cabin'
    _inherit = ['mail.thread']
    _order = 'ward_id, sequence, name'

    name = fields.Char(string='Bed / Cabin No', required=True)
    sequence = fields.Integer(default=10)
    ward_id = fields.Many2one('hms.ward', required=True, ondelete='restrict', index=True)
    ward_type = fields.Selection(related='ward_id.ward_type', store=True, index=True)
    floor = fields.Char(related='ward_id.floor')
    bed_type = fields.Selection([('normal', 'Normal'), ('gatch', 'Gatch / Semi-Fowler'), ('electric', 'Electric'),
                                 ('cot', 'Baby Cot'), ('incubator', 'Incubator'), ('ventilator', 'With Ventilator')],
                                default='normal')
    is_ac = fields.Boolean(string='AC')
    has_attached_bath = fields.Boolean(string='Attached Bath')
    telephone = fields.Char()
    product_id = fields.Many2one('product.product', string='Rent Item', required=True,
                                 domain=[('type', '=', 'service')],
                                 help='Service item used on the bill. Its price is the default daily rent.')
    daily_rate = fields.Monetary(required=True)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    state = fields.Selection([
        ('available', 'Available'),
        ('reserved', 'Reserved'),
        ('occupied', 'Occupied'),
        ('cleaning', 'Cleaning'),
        ('maintenance', 'Maintenance'),
    ], default='available', required=True, tracking=True, index=True)
    current_allocation_id = fields.Many2one('hms.bed.allocation', compute='_compute_current', store=True)
    admission_id = fields.Many2one('hms.admission', compute='_compute_current', store=True)
    patient_id = fields.Many2one('hms.patient', compute='_compute_current', store=True)
    allocation_ids = fields.One2many('hms.bed.allocation', 'bed_id')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', related='ward_id.company_id', store=True)
    color = fields.Integer(compute='_compute_color')

    _name_ward_uniq = models.Constraint('UNIQUE(name, ward_id)', 'Bed number must be unique inside a ward.')

    @api.depends('allocation_ids.state', 'allocation_ids.admission_id')
    def _compute_current(self):
        for bed in self:
            alloc = bed.allocation_ids.filtered(lambda a: a.state == 'active')[:1]
            bed.current_allocation_id = alloc
            bed.admission_id = alloc.admission_id
            bed.patient_id = alloc.admission_id.patient_id

    @api.depends('state')
    def _compute_color(self):
        colors = {'available': 10, 'reserved': 3, 'occupied': 1, 'cleaning': 4, 'maintenance': 8}
        for bed in self:
            bed.color = colors.get(bed.state, 0)

    @api.onchange('product_id')
    def _onchange_product(self):
        if self.product_id and not self.daily_rate:
            self.daily_rate = self.product_id.lst_price

    @api.depends('name', 'ward_id')
    def _compute_display_name(self):
        for bed in self:
            bed.display_name = f"{bed.ward_id.name} / {bed.name}" if bed.ward_id else bed.name

    def action_mark_available(self):
        for bed in self:
            if bed.state == 'occupied':
                raise UserError(_('Bed %s is occupied.', bed.display_name))
            bed.state = 'available'

    def action_mark_maintenance(self):
        for bed in self:
            if bed.state == 'occupied':
                raise UserError(_('Bed %s is occupied.', bed.display_name))
            bed.state = 'maintenance'

    def action_admit_here(self):
        self.ensure_one()
        if self.state != 'available':
            raise UserError(_('Bed %s is not available.', self.display_name))
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.admission', 'view_mode': 'form',
                'context': {'default_bed_id': self.id}}

    def action_open_admission(self):
        self.ensure_one()
        if not self.admission_id:
            raise UserError(_('No patient in this bed.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.admission', 'view_mode': 'form',
                'res_id': self.admission_id.id}


class HmsBedAllocation(models.Model):
    """One continuous stay of an admitted patient in one bed. Transfers close one and open the next."""
    _name = 'hms.bed.allocation'
    _description = 'Bed Allocation / Transfer History'
    _order = 'start_datetime, id'

    admission_id = fields.Many2one('hms.admission', required=True, ondelete='cascade', index=True)
    patient_id = fields.Many2one(related='admission_id.patient_id', store=True)
    bed_id = fields.Many2one('hms.bed', required=True, ondelete='restrict', index=True)
    ward_id = fields.Many2one(related='bed_id.ward_id', store=True)
    ward_type = fields.Selection(WARD_TYPES, required=True)
    category = fields.Selection(related='bed_id.product_id.hms_category')
    start_datetime = fields.Datetime(required=True, default=fields.Datetime.now)
    end_datetime = fields.Datetime()
    daily_rate = fields.Monetary(required=True)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    days = fields.Integer(compute='_compute_charge')
    amount = fields.Monetary(compute='_compute_charge')
    free_days = fields.Integer(help='Days covered by a package.')
    state = fields.Selection([('active', 'In Bed'), ('closed', 'Moved Out')], default='active', required=True,
                             index=True)
    transfer_reason = fields.Char()
    transferred_out = fields.Boolean(help='Closed because the patient moved to another bed.')
    moved_by = fields.Many2one('res.users', default=lambda self: self.env.user)

    @api.constrains('start_datetime', 'end_datetime')
    def _check_dates(self):
        for alloc in self:
            if alloc.end_datetime and alloc.end_datetime < alloc.start_datetime:
                raise ValidationError(_('Bed release time cannot be before the start time.'))

    @api.model
    def _days_between(self, start, end, grace_hours, transferred_out=False):
        hours = max((end - start).total_seconds() / 3600.0, 0.0)
        if transferred_out and hours <= grace_hours:
            return 0  # brief stay before a transfer: the next bed carries the day
        full = int(hours // 24)
        rest = hours - full * 24
        days = full + (1 if rest > grace_hours or full == 0 else 0)
        return max(days, 1)

    @api.depends('start_datetime', 'end_datetime', 'daily_rate', 'free_days', 'transferred_out')
    def _compute_charge(self):
        now = fields.Datetime.now()
        for alloc in self:
            if not alloc.start_datetime:
                alloc.days = 0
                alloc.amount = 0.0
                continue
            grace = alloc.admission_id.company_id.hms_bed_grace_hours or 0.0
            alloc.days = self._days_between(alloc.start_datetime, alloc.end_datetime or now, grace,
                                            alloc.transferred_out)
            alloc.amount = max(alloc.days - (alloc.free_days or 0), 0) * alloc.daily_rate

    def _bill_category(self):
        self.ensure_one()
        return self.bed_id.product_id.hms_category if self.bed_id.product_id.hms_category in (
            'icu', 'ccu', 'cabin') else ward_category(self.ward_type)
