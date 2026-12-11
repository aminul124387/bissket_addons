import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

SCHOOL_TZ = 'Asia/Dhaka'


def to_local(env, value):
    """UTC datetime -> naive datetime in the user's (default Bangladesh) time zone."""
    if not value:
        return value
    tz = pytz.timezone(env.user.tz or env.context.get('tz') or SCHOOL_TZ)
    return pytz.utc.localize(value).astimezone(tz).replace(tzinfo=None)


class IsmMeetingSlot(models.Model):
    _name = 'ism.meeting.slot'
    _description = 'Meeting Slot'
    _order = 'start, teacher_id'

    teacher_id = fields.Many2one('ism.teacher', string='Teacher', required=True, index=True)
    start = fields.Datetime(required=True, index=True)
    stop = fields.Datetime(required=True)
    duration = fields.Float(compute='_compute_duration', string='Duration (hours)')
    location = fields.Char(default=lambda self: _('Teachers\' Room'))
    mode = fields.Selection([('in_person', 'In Person'), ('phone', 'Phone Call'), ('online', 'Online')],
                            default='in_person', required=True)
    online_link = fields.Char()
    meeting_ids = fields.One2many('ism.meeting', 'slot_id', string='Meetings')
    is_booked = fields.Boolean(compute='_compute_is_booked', store=True)
    active = fields.Boolean(default=True)

    @api.constrains('start', 'stop')
    def _check_times(self):
        for rec in self:
            if rec.stop <= rec.start:
                raise ValidationError(_('A meeting slot must end after it starts.'))
            if self.search_count([('id', '!=', rec.id), ('teacher_id', '=', rec.teacher_id.id),
                                  ('start', '<', rec.stop), ('stop', '>', rec.start)]):
                raise ValidationError(_('%s already has a slot at this time.', rec.teacher_id.name))

    @api.depends('start', 'stop')
    def _compute_duration(self):
        for rec in self:
            rec.duration = (rec.stop - rec.start).total_seconds() / 3600.0 if rec.start and rec.stop else 0.0

    @api.depends('meeting_ids.state')
    def _compute_is_booked(self):
        for rec in self:
            rec.is_booked = any(m.state in ('requested', 'confirmed', 'done') for m in rec.meeting_ids)

    @api.depends('teacher_id', 'start')
    def _compute_display_name(self):
        for rec in self:
            local = to_local(self.env, rec.start)
            rec.display_name = '%s - %s' % (rec.teacher_id.name or '', local.strftime('%d %b %Y %I:%M %p')) \
                if local else rec.teacher_id.name or ''


class IsmMeeting(models.Model):
    _name = 'ism.meeting'
    _description = 'Parent-Teacher Meeting'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'start desc, id desc'

    name = fields.Char(string='Reference', readonly=True, copy=False, default='New')
    student_id = fields.Many2one('ism.student', string='Student', required=True, index=True)
    guardian_id = fields.Many2one('ism.guardian', string='Guardian', required=True, index=True,
                                  domain="[('student_ids', 'in', student_id)]")
    teacher_id = fields.Many2one('ism.teacher', string='Teacher', required=True, index=True, tracking=True)
    slot_id = fields.Many2one('ism.meeting.slot', string='Slot',
                              domain="[('teacher_id', '=', teacher_id), ('is_booked', '=', False), "
                                     "('start', '>=', context_today().strftime('%Y-%m-%d'))]")
    start = fields.Datetime(required=True, tracking=True, compute='_compute_from_slot', store=True, readonly=False,
                        precompute=True)
    stop = fields.Datetime(required=True, compute='_compute_from_slot', store=True, readonly=False,
                        precompute=True)
    mode = fields.Selection([('in_person', 'In Person'), ('phone', 'Phone Call'), ('online', 'Online')],
                            default='in_person', required=True, compute='_compute_from_slot', store=True,
                            readonly=False, precompute=True)
    location = fields.Char(compute='_compute_from_slot', store=True, readonly=False,
                        precompute=True)
    online_link = fields.Char(compute='_compute_from_slot', store=True, readonly=False,
                        precompute=True)
    purpose = fields.Selection([
        ('academic', 'Academic Progress'),
        ('result', 'Exam Result'),
        ('behaviour', 'Behaviour / Discipline'),
        ('attendance', 'Attendance'),
        ('fees', 'Fees'),
        ('health', 'Health'),
        ('other', 'Other'),
    ], default='academic', required=True)
    agenda = fields.Text()
    requested_by = fields.Selection([('school', 'School'), ('parent', 'Parent')], default='school',
                                    required=True)
    state = fields.Selection([
        ('requested', 'Requested'),
        ('confirmed', 'Confirmed'),
        ('done', 'Held'),
        ('no_show', 'No Show'),
        ('cancel', 'Cancelled'),
    ], default='requested', required=True, tracking=True, index=True)
    minutes = fields.Html(string='Meeting Notes')
    follow_up = fields.Text(string='Action Points')
    cancel_reason = fields.Char()
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.constrains('start', 'stop')
    def _check_times(self):
        for rec in self:
            if rec.stop <= rec.start:
                raise ValidationError(_('The meeting must end after it starts.'))

    @api.constrains('slot_id', 'state')
    def _check_slot(self):
        for rec in self.filtered(lambda m: m.slot_id and m.state in ('requested', 'confirmed')):
            others = rec.slot_id.meeting_ids.filtered(
                lambda m: m != rec and m.state in ('requested', 'confirmed', 'done'))
            if others:
                raise ValidationError(_('This slot of %s is already booked.', rec.teacher_id.name))

    @api.depends('slot_id')
    def _compute_from_slot(self):
        for rec in self:
            slot = rec.slot_id
            if slot:
                rec.update({'start': slot.start, 'stop': slot.stop, 'mode': slot.mode, 'location': slot.location,
                            'online_link': slot.online_link})
            elif not rec.start:
                rec.start = rec.stop = False
                rec.mode = rec.mode or 'in_person'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('ism.meeting') or 'New'
        meetings = super().create(vals_list)
        for meeting in meetings:
            meeting.message_subscribe(partner_ids=meeting.guardian_id.partner_id.ids)
        return meetings

    @api.onchange('student_id')
    def _onchange_student_id(self):
        student = self.student_id
        if student:
            if self.guardian_id not in student.guardian_ids:
                self.guardian_id = student.primary_guardian_id
            if not self.teacher_id:
                self.teacher_id = student.section_id.teacher_id or student.class_id.class_teacher_id

    def _local_start(self):
        self.ensure_one()
        return to_local(self.env, self.start)

    def _when_text(self):
        local = self._local_start()
        return local.strftime('%d %b %Y, %I:%M %p') if local else ''

    def action_confirm(self):
        template = self.env.ref('ideal_school_management.mail_template_meeting_confirmed')
        messages = self.env['ism.whatsapp.message']
        for meeting in self:
            if meeting.state != 'requested':
                raise UserError(_('Only requested meetings can be confirmed.'))
            meeting.state = 'confirmed'
            where = meeting.online_link if meeting.mode == 'online' else meeting.location or ''
            body = _('Dear %(guardian)s, your meeting with %(teacher)s about %(student)s is confirmed for '
                     '%(when)s%(where)s. Ref: %(ref)s - %(school)s',
                     guardian=meeting.guardian_id.name, teacher=meeting.teacher_id.name,
                     student=meeting.student_id.name, when=meeting._when_text(),
                     where=(' (%s)' % where) if where else '', ref=meeting.name, school=meeting.company_id.name)
            messages |= meeting._message_guardian(body)
            if meeting.guardian_id.email:
                template.send_mail(meeting.id)
        if messages.filtered(lambda m: m.state == 'pending'):
            return self.env['ism.whatsapp.message']._action_outbox(messages)
        return True

    def _message_guardian(self, body):
        self.ensure_one()
        number = self.guardian_id._whatsapp_number()
        if not number:
            return self.env['ism.whatsapp.message']
        return self.env['ism.whatsapp.message']._queue([{
            'recipient': self.guardian_id.name, 'guardian_id': self.guardian_id.id, 'student_id': self.student_id.id,
            'number': number, 'body': body, 'purpose': 'meeting', 'res_model': self._name, 'res_id': self.id,
        }])

    def action_done(self):
        self.filtered(lambda m: m.state in ('requested', 'confirmed')).write({'state': 'done'})

    def action_no_show(self):
        self.filtered(lambda m: m.state == 'confirmed').write({'state': 'no_show'})

    def action_cancel(self):
        for meeting in self.filtered(lambda m: m.state in ('requested', 'confirmed')):
            was_confirmed = meeting.state == 'confirmed'
            meeting.state = 'cancel'  # a cancelled meeting frees its slot (see is_booked)
            if was_confirmed:
                meeting._message_guardian(_('Dear %(guardian)s, the meeting %(ref)s on %(when)s is cancelled. '
                                            '%(reason)s- %(school)s', guardian=meeting.guardian_id.name,
                                            ref=meeting.name, when=meeting._when_text(),
                                            reason=(meeting.cancel_reason + '. ') if meeting.cancel_reason else '',
                                            school=meeting.company_id.name))
        return True

    def action_reset(self):
        self.filtered(lambda m: m.state in ('cancel', 'no_show')).write({'state': 'requested'})
