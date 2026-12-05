"""Ambulance service: vehicles, drivers, trips with step-by-step tracking, expenses."""
from urllib.parse import quote_plus

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .hms_common import BLOOD_GROUPS

TRIP_STATES = [
    ('draft', 'Booked'),
    ('dispatched', 'Dispatched'),
    ('at_pickup', 'At Pickup'),
    ('on_board', 'Patient On Board'),
    ('at_destination', 'Reached Destination'),
    ('done', 'Completed'),
    ('cancelled', 'Cancelled'),
]
ACTIVE_TRIP_STATES = ('dispatched', 'at_pickup', 'on_board', 'at_destination')


def _maps_url(lat=0.0, lng=0.0, place=''):
    if lat or lng:
        return f'https://www.google.com/maps/search/?api=1&query={lat},{lng}'
    if place:
        return f'https://www.google.com/maps/search/?api=1&query={quote_plus(place)}'
    return False


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
class HmsAmbulanceDriver(models.Model):
    _name = 'hms.ambulance.driver'
    _description = 'Ambulance Driver'
    _inherit = ['mail.thread']
    _order = 'name'

    name = fields.Char(required=True, tracking=True)
    image_1920 = fields.Image(string='Photo', max_width=512, max_height=512)
    code = fields.Char(string='Employee ID')
    phone = fields.Char(required=True, tracking=True)
    phone2 = fields.Char(string='Alternate Phone')
    nid = fields.Char(string='NID No')
    date_of_birth = fields.Date()
    blood_group = fields.Selection(BLOOD_GROUPS)
    address = fields.Text()
    joining_date = fields.Date()
    license_no = fields.Char(string='Driving License No', required=True, tracking=True)
    license_type = fields.Selection([('light', 'Light'), ('medium', 'Medium'), ('heavy', 'Heavy'),
                                     ('professional', 'Professional')], default='professional')
    license_expiry = fields.Date(tracking=True)
    license_expired = fields.Boolean(compute='_compute_license_expired')
    emergency_contact = fields.Char(string='Emergency Contact Name')
    emergency_phone = fields.Char(string='Emergency Contact Phone')
    ambulance_id = fields.Many2one('hms.ambulance', string='Assigned Ambulance', tracking=True)
    user_id = fields.Many2one('res.users', string='Related User',
                              help='Lets the driver open his own trips and post location updates.')
    state = fields.Selection([('available', 'Available'), ('on_trip', 'On Trip'), ('off_duty', 'Off Duty'),
                              ('leave', 'On Leave')], string='Duty Status', default='available',
                             required=True, tracking=True)
    trip_ids = fields.One2many('hms.ambulance.trip', 'driver_id')
    trip_count = fields.Integer(compute='_compute_trip_stats')
    total_km = fields.Float(string='Total Distance (km)', compute='_compute_trip_stats')
    current_trip_id = fields.Many2one('hms.ambulance.trip', compute='_compute_trip_stats')
    note = fields.Text()
    active = fields.Boolean(default=True)

    _license_uniq = models.Constraint('UNIQUE(license_no)', 'This driving license number is already registered.')

    @api.depends('license_expiry')
    def _compute_license_expired(self):
        today = fields.Date.context_today(self)
        for driver in self:
            driver.license_expired = bool(driver.license_expiry and driver.license_expiry < today)

    @api.depends('trip_ids.state', 'trip_ids.distance_km')
    def _compute_trip_stats(self):
        for driver in self:
            done = driver.trip_ids.filtered(lambda t: t.state == 'done')
            driver.trip_count = len(driver.trip_ids)
            driver.total_km = sum(done.mapped('distance_km'))
            driver.current_trip_id = driver.trip_ids.filtered(lambda t: t.state in ACTIVE_TRIP_STATES)[:1]

    def action_view_trips(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Trips of %s', self.name), 'res_model': 'hms.ambulance.trip',
            'view_mode': 'list,form', 'domain': [('driver_id', '=', self.id)],
            'context': {'default_driver_id': self.id},
        }

    def action_set_available(self):
        self.filtered(lambda d: d.state != 'on_trip').state = 'available'

    def action_set_off_duty(self):
        if self.filtered(lambda d: d.state == 'on_trip'):
            raise UserError(_('A driver on a trip cannot go off duty. Complete the trip first.'))
        self.state = 'off_duty'


# ---------------------------------------------------------------------------
# Ambulance
# ---------------------------------------------------------------------------
class HmsAmbulance(models.Model):
    _name = 'hms.ambulance'
    _description = 'Ambulance'
    _inherit = ['mail.thread']
    _order = 'name'

    name = fields.Char(required=True)
    vehicle_no = fields.Char(string='Registration No', required=True)
    ambulance_type = fields.Selection([('basic', 'Basic'), ('ac', 'AC'), ('icu', 'ICU Ambulance'),
                                       ('freezer', 'Freezer Van')], default='basic')
    driver_id = fields.Many2one('hms.ambulance.driver', string='Regular Driver', tracking=True)
    driver_name = fields.Char(related='driver_id.name', string='Driver Name')
    driver_phone = fields.Char(related='driver_id.phone', string='Driver Phone')
    product_id = fields.Many2one('product.product', string='Charge Item', required=True,
                                 domain=[('type', '=', 'service')])
    base_fare = fields.Float()
    per_km_rate = fields.Float(string='Rate per km')
    odometer = fields.Float(string='Odometer (km)', help='Updated from the odometer reading at the end of each trip.')
    fitness_expiry = fields.Date(string='Fitness Valid Until')
    insurance_expiry = fields.Date(string='Insurance Valid Until')
    tax_token_expiry = fields.Date(string='Tax Token Valid Until')
    state = fields.Selection([('available', 'Available'), ('on_trip', 'On Trip'), ('maintenance', 'Maintenance')],
                             default='available', tracking=True)
    trip_ids = fields.One2many('hms.ambulance.trip', 'ambulance_id')
    expense_ids = fields.One2many('hms.ambulance.expense', 'ambulance_id')
    current_trip_id = fields.Many2one('hms.ambulance.trip', compute='_compute_current_trip')
    current_status = fields.Char(compute='_compute_current_trip')
    current_location = fields.Char(compute='_compute_current_trip')
    last_update = fields.Datetime(compute='_compute_current_trip')
    location_url = fields.Char(string='Map', compute='_compute_current_trip')
    trip_count = fields.Integer(compute='_compute_current_trip')
    active = fields.Boolean(default=True)

    @api.depends('trip_ids.state', 'trip_ids.log_ids')
    def _compute_current_trip(self):
        labels = dict(TRIP_STATES)
        for amb in self:
            trip = amb.trip_ids.filtered(lambda t: t.state in ACTIVE_TRIP_STATES)[:1]
            amb.current_trip_id = trip
            amb.trip_count = len(amb.trip_ids)
            amb.current_status = labels.get(trip.state) if trip else False
            amb.current_location = trip.current_location if trip else False
            amb.last_update = trip.last_update if trip else False
            amb.location_url = trip.location_url if trip else False

    def action_view_trips(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Trips of %s', self.name), 'res_model': 'hms.ambulance.trip',
            'view_mode': 'list,form', 'domain': [('ambulance_id', '=', self.id)],
            'context': {'default_ambulance_id': self.id},
        }

    def action_open_current_trip(self):
        self.ensure_one()
        if not self.current_trip_id:
            return False
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.ambulance.trip', 'view_mode': 'form',
                'res_id': self.current_trip_id.id}

    def action_mark_available(self):
        self.filtered(lambda a: a.state == 'maintenance').state = 'available'

    def action_mark_maintenance(self):
        if self.filtered(lambda a: a.state == 'on_trip'):
            raise UserError(_('The ambulance is on a trip. Complete the trip first.'))
        self.state = 'maintenance'


# ---------------------------------------------------------------------------
# Trip with tracking
# ---------------------------------------------------------------------------
class HmsAmbulanceTrip(models.Model):
    _name = 'hms.ambulance.trip'
    _description = 'Ambulance Trip'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(readonly=True, copy=False, default='New')
    trip_type = fields.Selection([('emergency', 'Emergency Pickup'), ('pickup', 'Patient Pickup'),
                                  ('drop', 'Patient Drop / Discharge'), ('transfer', 'Hospital Transfer'),
                                  ('dead_body', 'Dead Body Carrying'), ('other', 'Other')],
                                 default='emergency', required=True)
    priority = fields.Selection([('0', 'Normal'), ('1', 'Urgent'), ('2', 'Critical')], default='0')
    ambulance_id = fields.Many2one('hms.ambulance', required=True, tracking=True,
                                   domain="[('state', '=', 'available')]")
    driver_id = fields.Many2one('hms.ambulance.driver', string='Driver', tracking=True,
                                compute='_compute_driver', store=True, readonly=False,
                                domain="[('state', '=', 'available')]")
    driver_phone = fields.Char(related='driver_id.phone', string='Driver Phone')
    helper_name = fields.Char(string='Paramedic / Helper')
    patient_id = fields.Many2one('hms.patient', required=True)
    admission_id = fields.Many2one('hms.admission', string='Admission',
                                   domain="[('patient_id', '=', patient_id)]")
    caller_name = fields.Char()
    caller_phone = fields.Char()
    pickup = fields.Char(string='Pickup From', required=True)
    destination = fields.Char(string='Destination', required=True)
    route_url = fields.Char(string='Route Map', compute='_compute_route_url')
    booked_datetime = fields.Datetime(string='Booked At', default=fields.Datetime.now, readonly=True)
    start_datetime = fields.Datetime(string='Dispatched At', copy=False)
    pickup_datetime = fields.Datetime(string='Reached Pickup At', copy=False)
    onboard_datetime = fields.Datetime(string='Patient On Board At', copy=False)
    destination_datetime = fields.Datetime(string='Reached Destination At', copy=False)
    end_datetime = fields.Datetime(string='Completed At', copy=False)
    response_minutes = fields.Integer(string='Response Time (min)', compute='_compute_durations', store=True,
                                      help='From dispatch to reaching the pickup point.')
    duration_minutes = fields.Integer(string='Trip Time (min)', compute='_compute_durations', store=True)
    odometer_start = fields.Float(string='Odometer Start', copy=False)
    odometer_end = fields.Float(string='Odometer End', copy=False)
    distance_km = fields.Float(string='Distance (km)', compute='_compute_distance', store=True, readonly=False)
    charge = fields.Float(compute='_compute_charge', store=True, readonly=False)
    bill_id = fields.Many2one('hms.bill', readonly=True, copy=False)
    log_ids = fields.One2many('hms.ambulance.trip.log', 'trip_id', string='Tracking', copy=False)
    current_location = fields.Char(compute='_compute_tracking')
    last_update = fields.Datetime(compute='_compute_tracking')
    location_url = fields.Char(string='Last Location Map', compute='_compute_tracking')
    note = fields.Text()
    state = fields.Selection(TRIP_STATES, default='draft', tracking=True, required=True)

    @api.depends('ambulance_id')
    def _compute_driver(self):
        for trip in self:
            if trip.state == 'draft' and trip.ambulance_id.driver_id:
                trip.driver_id = trip.ambulance_id.driver_id
            else:
                trip.driver_id = trip.driver_id

    @api.depends('pickup', 'destination')
    def _compute_route_url(self):
        for trip in self:
            trip.route_url = (trip.pickup and trip.destination) and (
                'https://www.google.com/maps/dir/?api=1&origin=%s&destination=%s'
                % (quote_plus(trip.pickup), quote_plus(trip.destination)))

    @api.depends('start_datetime', 'pickup_datetime', 'end_datetime')
    def _compute_durations(self):
        def minutes(a, b):
            return int((b - a).total_seconds() // 60) if a and b and b >= a else 0
        for trip in self:
            trip.response_minutes = minutes(trip.start_datetime, trip.pickup_datetime)
            trip.duration_minutes = minutes(trip.start_datetime, trip.end_datetime)

    @api.depends('odometer_start', 'odometer_end')
    def _compute_distance(self):
        for trip in self:
            if trip.odometer_end and trip.odometer_end >= trip.odometer_start:
                trip.distance_km = trip.odometer_end - trip.odometer_start
            else:
                trip.distance_km = trip.distance_km

    @api.depends('ambulance_id', 'distance_km')
    def _compute_charge(self):
        for trip in self:
            trip.charge = trip.ambulance_id.base_fare + trip.ambulance_id.per_km_rate * trip.distance_km

    @api.depends('log_ids', 'state')
    def _compute_tracking(self):
        for trip in self:
            last = trip.log_ids.sorted(lambda l: (l.datetime, l.id))[-1:]
            located = trip.log_ids.filtered(lambda l: l.location or l.latitude or l.longitude) \
                .sorted(lambda l: (l.datetime, l.id))[-1:]
            trip.last_update = last.datetime
            trip.current_location = located.location or (
                located and f'{located.latitude:.5f}, {located.longitude:.5f}') or False
            trip.location_url = located.map_url if located else False

    @api.constrains('odometer_start', 'odometer_end')
    def _check_odometer(self):
        for trip in self:
            if trip.odometer_end and trip.odometer_end < trip.odometer_start:
                raise ValidationError(_('Odometer end cannot be less than odometer start.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.ambulance.trip') or 'New'
        trips = super().create(vals_list)
        for trip in trips:
            trip._log('draft', location=trip.pickup, note=_('Trip booked'))
        return trips

    # -------------------------------------------------------------- tracking helpers
    def _log(self, status, location=False, latitude=0.0, longitude=0.0, note=False):
        self.ensure_one()
        return self.env['hms.ambulance.trip.log'].create({
            'trip_id': self.id, 'status': status, 'location': location,
            'latitude': latitude, 'longitude': longitude, 'note': note,
        })

    def _advance(self, from_states, to_state, date_field, location=False):
        now = fields.Datetime.now()
        for trip in self:
            if trip.state not in from_states:
                raise UserError(_('Trip %(t)s is "%(s)s"; this step is not possible now.',
                                  t=trip.name, s=dict(TRIP_STATES)[trip.state]))
            trip.write({'state': to_state, date_field: now})
            trip._log(to_state, location=location and trip[location])

    # -------------------------------------------------------------- actions
    def action_start(self):
        """Dispatch: the ambulance and driver leave for the pickup point."""
        for trip in self:
            if trip.state != 'draft':
                raise UserError(_('Only booked trips can be dispatched.'))
            if trip.ambulance_id.state != 'available':
                raise UserError(_('Ambulance %s is not available.', trip.ambulance_id.name))
            if not trip.driver_id:
                raise UserError(_('Select the driver for trip %s.', trip.name))
            if trip.driver_id.state != 'available':
                raise UserError(_('Driver %(d)s is %(s)s.', d=trip.driver_id.name,
                                  s=dict(trip.driver_id._fields['state'].selection)[trip.driver_id.state]))
            if trip.driver_id.license_expired:
                raise UserError(_('The driving license of %s has expired.', trip.driver_id.name))
            trip.ambulance_id.state = 'on_trip'
            trip.driver_id.state = 'on_trip'
            if not trip.odometer_start:
                trip.odometer_start = trip.ambulance_id.odometer
        self._advance(('draft',), 'dispatched', 'start_datetime')
        return True

    def action_reach_pickup(self):
        self._advance(('dispatched',), 'at_pickup', 'pickup_datetime', location='pickup')
        return True

    def action_patient_on_board(self):
        self._advance(('at_pickup',), 'on_board', 'onboard_datetime')
        return True

    def action_reach_destination(self):
        self._advance(('on_board',), 'at_destination', 'destination_datetime', location='destination')
        return True

    def action_complete(self):
        """Back at base: free the ambulance and driver and make the bill."""
        for trip in self:
            if trip.state not in ACTIVE_TRIP_STATES:
                raise UserError(_('Only trips on the road can be completed.'))
            if trip.odometer_end and trip.odometer_end > trip.ambulance_id.odometer:
                trip.ambulance_id.odometer = trip.odometer_end
        self._advance(ACTIVE_TRIP_STATES, 'done', 'end_datetime')
        for trip in self:
            trip.ambulance_id.state = 'available'
            if trip.driver_id.state == 'on_trip':
                trip.driver_id.state = 'available'
            if trip.charge and not trip.bill_id:
                trip.bill_id = self.env['hms.bill'].create({
                    'bill_type': 'ambulance', 'patient_id': trip.patient_id.id,
                    'line_ids': [(0, 0, {'product_id': trip.ambulance_id.product_id.id, 'category': 'ambulance',
                                         'name': _('Ambulance %(f)s to %(t)s (%(k)s km)', f=trip.pickup,
                                                   t=trip.destination, k=trip.distance_km),
                                         'quantity': 1, 'price_unit': trip.charge})],
                })
        return True

    def action_cancel(self):
        for trip in self:
            if trip.state in ('done', 'cancelled'):
                continue
            if trip.state in ACTIVE_TRIP_STATES:
                trip.ambulance_id.state = 'available'
                if trip.driver_id.state == 'on_trip':
                    trip.driver_id.state = 'available'
            trip.state = 'cancelled'
            trip._log('cancelled')
        return True

    def action_update_location(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Update Location'), 'res_model': 'hms.ambulance.location.wizard',
            'view_mode': 'form', 'target': 'new', 'context': {'default_trip_id': self.id},
        }

    def action_open_bill(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form', 'res_id': self.bill_id.id}

    def action_print_trip_sheet(self):
        return self.env.ref('general_hospital_v_03.action_report_hms_ambulance_trip').report_action(self)


class HmsAmbulanceTripLog(models.Model):
    _name = 'hms.ambulance.trip.log'
    _description = 'Ambulance Trip Tracking'
    _order = 'datetime desc, id desc'

    trip_id = fields.Many2one('hms.ambulance.trip', required=True, ondelete='cascade', index=True)
    ambulance_id = fields.Many2one(related='trip_id.ambulance_id', store=True)
    datetime = fields.Datetime(string='Time', default=fields.Datetime.now, required=True)
    status = fields.Selection(TRIP_STATES + [('location', 'Location Update')], required=True, default='location')
    location = fields.Char()
    latitude = fields.Float(digits=(10, 7))
    longitude = fields.Float(digits=(10, 7))
    map_url = fields.Char(string='Map', compute='_compute_map_url')
    note = fields.Char()
    user_id = fields.Many2one('res.users', string='Updated By', default=lambda self: self.env.user)

    @api.depends('latitude', 'longitude', 'location')
    def _compute_map_url(self):
        for log in self:
            log.map_url = _maps_url(log.latitude, log.longitude, log.location)


class HmsAmbulanceLocationWizard(models.TransientModel):
    _name = 'hms.ambulance.location.wizard'
    _description = 'Update Ambulance Location'

    trip_id = fields.Many2one('hms.ambulance.trip', required=True)
    location = fields.Char(string='Current Location', help='Road, area or landmark, e.g. "Mirpur 10 circle".')
    latitude = fields.Float(digits=(10, 7))
    longitude = fields.Float(digits=(10, 7))
    note = fields.Char(help='e.g. traffic jam, patient condition, expected arrival time')

    def action_confirm(self):
        self.ensure_one()
        if not (self.location or self.latitude or self.longitude or self.note):
            raise UserError(_('Enter the location, the GPS coordinates or a note.'))
        if self.trip_id.state not in ACTIVE_TRIP_STATES:
            raise UserError(_('Location can only be updated while the trip is on the road.'))
        self.trip_id._log('location', self.location, self.latitude, self.longitude, self.note)
        return {'type': 'ir.actions.act_window_close'}


# ---------------------------------------------------------------------------
# Expenses
# ---------------------------------------------------------------------------
class HmsAmbulanceExpense(models.Model):
    _name = 'hms.ambulance.expense'
    _description = 'Ambulance Expense'
    _order = 'date desc'

    ambulance_id = fields.Many2one('hms.ambulance', required=True)
    driver_id = fields.Many2one('hms.ambulance.driver', string='Driver')
    trip_id = fields.Many2one('hms.ambulance.trip', string='Trip', domain="[('ambulance_id', '=', ambulance_id)]")
    date = fields.Date(default=fields.Date.context_today, required=True)
    expense_type = fields.Selection([('fuel', 'Fuel'), ('repair', 'Repair'), ('driver', 'Driver Allowance'),
                                     ('toll', 'Toll / Parking'), ('other', 'Other')], default='fuel', required=True)
    amount = fields.Float(required=True)
    vendor_id = fields.Many2one('res.partner')
    account_id = fields.Many2one('account.account', string='Expense Account', required=True)
    note = fields.Char()
    move_id = fields.Many2one('account.move', readonly=True, copy=False)

    def action_post(self):
        for exp in self.filtered(lambda e: not e.move_id):
            if not exp.vendor_id:
                raise UserError(_('Select the vendor to create the expense bill.'))
            move = self.env['account.move'].create({
                'move_type': 'in_invoice', 'partner_id': exp.vendor_id.id, 'invoice_date': exp.date,
                'ref': _('%(a)s %(t)s', a=exp.ambulance_id.name,
                         t=dict(self._fields['expense_type'].selection)[exp.expense_type]),
                'invoice_line_ids': [(0, 0, {'name': exp.note or exp.expense_type, 'quantity': 1,
                                             'price_unit': exp.amount, 'account_id': exp.account_id.id,
                                             'tax_ids': [(6, 0, [])]})],
            })
            move.action_post()
            exp.move_id = move
        return True
