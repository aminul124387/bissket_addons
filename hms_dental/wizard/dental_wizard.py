from odoo import _, fields, models
from odoo.exceptions import UserError


class HmsDentalEscalateWizard(models.TransientModel):
    _name = 'hms.dental.escalate.wizard'
    _description = 'Escalate Dental Case'

    case_id = fields.Many2one('hms.dental.case', required=True)
    current_dentist_id = fields.Many2one(related='case_id.dentist_id', string='Current Dentist')
    to_dentist_id = fields.Many2one('hms.doctor', string='Escalate To', required=True,
                                    domain=[('is_dentist', '=', True), ('state', '=', 'active')])
    to_specialty = fields.Selection(related='to_dentist_id.dental_specialty', string='Specialty')
    reason = fields.Text(required=True)
    move_open_treatments = fields.Boolean(string='Give Open Treatments to the New Dentist', default=True)

    def action_escalate(self):
        self.ensure_one()
        case = self.case_id
        if case.state in ('done', 'cancelled'):
            raise UserError(_('Closed cases cannot be escalated.'))
        if self.to_dentist_id == case.dentist_id:
            raise UserError(_('Choose another dentist.'))
        self.env['hms.dental.escalation'].create({
            'case_id': case.id, 'from_dentist_id': case.dentist_id.id,
            'to_dentist_id': self.to_dentist_id.id, 'reason': self.reason,
        })
        old = case.dentist_id
        case.dentist_id = self.to_dentist_id
        if self.move_open_treatments:
            case.treatment_ids.filtered(lambda t: t.state in ('planned', 'in_progress')).write(
                {'dentist_id': self.to_dentist_id.id})
        case.message_post(body=_('Case escalated from %(a)s to %(b)s. Reason: %(r)s',
                                 a=old.name, b=self.to_dentist_id.name, r=self.reason))
        if self.to_dentist_id.user_id:
            case.activity_schedule('mail.mail_activity_data_todo', user_id=self.to_dentist_id.user_id.id,
                                   summary=_('Escalated dental case %s', case.name), note=self.reason)
        return {'type': 'ir.actions.act_window_close'}
