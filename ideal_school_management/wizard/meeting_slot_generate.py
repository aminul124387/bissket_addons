from datetime import datetime, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..models.meeting import SCHOOL_TZ

WEEKDAYS = [('5', 'Saturday'), ('6', 'Sunday'), ('0', 'Monday'), ('1', 'Tuesday'), ('2', 'Wednesday'),
            ('3', 'Thursday'), ('4', 'Friday')]


class IsmMeetingSlotGenerate(models.TransientModel):
    _name = 'ism.meeting.slot.generate'
    _description = 'Create Meeting Slots'

    teacher_ids = fields.Many2many('ism.teacher', string='Teachers', required=True,
                                   default=lambda self: self.env['ism.teacher']._current())
    date_from = fields.Date(required=True, default=lambda self: fields.Date.context_today(self) + timedelta(days=1))
    date_to = fields.Date(required=True, default=lambda self: fields.Date.context_today(self) + timedelta(days=7))
    sat = fields.Boolean(string='Saturday', default=True)
    sun = fields.Boolean(string='Sunday', default=True)
    mon = fields.Boolean(string='Monday', default=True)
    tue = fields.Boolean(string='Tuesday', default=True)
    wed = fields.Boolean(string='Wednesday', default=True)
    thu = fields.Boolean(string='Thursday', default=True)
    fri = fields.Boolean(string='Friday')
    hour_from = fields.Float(string='From', default=12.0, required=True)
    hour_to = fields.Float(string='To', default=14.0, required=True)
    duration = fields.Integer(string='Minutes per Meeting', default=20, required=True)
    mode = fields.Selection([('in_person', 'In Person'), ('phone', 'Phone Call'), ('online', 'Online')],
                            default='in_person', required=True)
    location = fields.Char(default=lambda self: _("Teachers' Room"))
    online_link = fields.Char()

    @api.constrains('hour_from', 'hour_to', 'duration', 'date_from', 'date_to')
    def _check_values(self):
        for rec in self:
            if rec.hour_to <= rec.hour_from or rec.duration <= 0:
                raise ValidationError(_('Check the time window and meeting length.'))
            if rec.date_to < rec.date_from or (rec.date_to - rec.date_from).days > 92:
                raise ValidationError(_('Choose a date range of at most three months.'))

    def action_generate(self):
        self.ensure_one()
        days = {5: self.sat, 6: self.sun, 0: self.mon, 1: self.tue, 2: self.wed, 3: self.thu, 4: self.fri}
        tz = pytz.timezone(self.env.user.tz or SCHOOL_TZ)
        Slot = self.env['ism.meeting.slot']
        vals_list = []
        day = self.date_from
        while day <= self.date_to:
            if days[day.weekday()]:
                minute = int(round(self.hour_from * 60))
                while minute + self.duration <= int(round(self.hour_to * 60)):
                    local = datetime.combine(day, datetime.min.time()) + timedelta(minutes=minute)
                    start = tz.localize(local).astimezone(pytz.utc).replace(tzinfo=None)
                    stop = start + timedelta(minutes=self.duration)
                    for teacher in self.teacher_ids:
                        if not Slot.search_count([('teacher_id', '=', teacher.id), ('start', '<', stop),
                                                  ('stop', '>', start)]):
                            vals_list.append({'teacher_id': teacher.id, 'start': start, 'stop': stop,
                                              'mode': self.mode, 'location': self.location,
                                              'online_link': self.online_link})
                    minute += self.duration
            day += timedelta(days=1)
        if not vals_list:
            raise UserError(_('No new slot fits the selection (the teachers may already have slots then).'))
        slots = Slot.create(vals_list)
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_meeting_slot')
        action['domain'] = [('id', 'in', slots.ids)]
        return action
