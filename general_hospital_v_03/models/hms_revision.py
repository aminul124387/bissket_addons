"""Revision and cancellation remarks for admissions, investigation bills and lab orders.

Every revise / cancel goes through a wizard that asks for a reason and remarks; the result is kept in
hms.revision.log (one line per action, with the old -> new values), shown on the record and in a report menu.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

REMARK_TARGETS = [
    ('all', 'All'),
    ('admission', 'Admission'),
    ('investigation', 'Investigation Bill'),
    ('lab', 'Lab Order'),
]


class HmsCancelReason(models.Model):
    _name = 'hms.cancel.reason'
    _description = 'Cancel / Revision Reason'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    applies_to = fields.Selection(REMARK_TARGETS, default='all', required=True)
    action = fields.Selection([('both', 'Cancel & Revise'), ('cancel', 'Cancel Only'), ('revise', 'Revise Only')],
                              default='both', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.model
    def _domain_for(self, target, action):
        return [('applies_to', 'in', ('all', target)), ('action', 'in', ('both', action))]


class HmsRevisionLog(models.Model):
    _name = 'hms.revision.log'
    _description = 'Revision / Cancellation Remark'
    _order = 'date desc, id desc'

    date = fields.Datetime(default=fields.Datetime.now, required=True, readonly=True)
    action = fields.Selection([('revise', 'Revised'), ('cancel', 'Cancelled'), ('partial_cancel', 'Item Cancelled')],
                              required=True, readonly=True)
    target = fields.Selection(REMARK_TARGETS[1:], required=True, readonly=True)
    admission_id = fields.Many2one('hms.admission', index=True, ondelete='cascade', readonly=True)
    bill_id = fields.Many2one('hms.bill', string='Bill', index=True, ondelete='cascade', readonly=True)
    new_bill_id = fields.Many2one('hms.bill', string='Revised Bill', ondelete='set null', readonly=True)
    lab_test_id = fields.Many2one('hms.lab.test', string='Lab Order', index=True, ondelete='cascade', readonly=True)
    patient_id = fields.Many2one('hms.patient', index=True, readonly=True)
    revision_no = fields.Integer(readonly=True)
    reason_id = fields.Many2one('hms.cancel.reason', string='Reason', readonly=True)
    remarks = fields.Text(required=True, readonly=True)
    changes = fields.Text(string='What Changed', readonly=True)
    user_id = fields.Many2one('res.users', string='By', default=lambda self: self.env.user, required=True,
                              readonly=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, readonly=True)
    reference = fields.Char(compute='_compute_reference')

    @api.depends('admission_id', 'bill_id', 'lab_test_id')
    def _compute_reference(self):
        for log in self:
            log.reference = (log.lab_test_id or log.bill_id or log.admission_id).display_name

    @api.model
    def _record(self, record, action, remarks, reason=False, changes=False, **extra):
        """Write one remark line for an admission / bill / lab order."""
        remarks = (remarks or '').strip()
        if not remarks:
            raise UserError(_('Remarks are required.'))
        vals = {'action': action, 'remarks': remarks, 'reason_id': reason.id if reason else False,
                'changes': changes or False, 'patient_id': record.patient_id.id,
                'company_id': record.company_id.id or self.env.company.id}
        if record._name == 'hms.admission':
            vals.update(target='admission', admission_id=record.id, revision_no=record.revision_no)
        elif record._name == 'hms.bill':
            vals.update(target='investigation', bill_id=record.id, admission_id=record.admission_id.id,
                        revision_no=record.revision_no)
        else:
            vals.update(target='lab', lab_test_id=record.id, bill_id=record.bill_id.id,
                        admission_id=record.admission_id.id)
        vals.update(extra)
        return self.create(vals)

    @api.model
    def _remark_text(self, reason, remarks):
        return ': '.join(filter(None, [reason.name if reason else False, (remarks or '').strip()]))

    @api.model
    def _describe_changes(self, record, new_vals):
        """'Field: old -> new' lines for the values that really change."""
        lines = []
        for name, value in new_vals.items():
            field = record._fields[name]
            old = record[name]
            if field.type == 'many2one':
                new = record.env[field.comodel_name].browse(value) if value else record.env[field.comodel_name]
                if old == new:
                    continue
                old_txt, new_txt = old.display_name or '-', new.display_name or '-'
            elif field.type == 'selection':
                if old == value:
                    continue
                sel = dict(field._description_selection(record.env))
                old_txt, new_txt = sel.get(old, '-'), sel.get(value, '-')
            elif field.type == 'datetime':
                new = fields.Datetime.to_datetime(value)
                if old == new:
                    continue
                fmt = lambda dt: fields.Datetime.context_timestamp(record, dt).strftime('%d/%m/%Y %H:%M') \
                    if dt else '-'
                old_txt, new_txt = fmt(old), fmt(new)
            else:
                if (old or False) == (value or False):
                    continue
                old_txt, new_txt = old or '-', value or '-'
            lines.append(f'{field.string}: {old_txt} -> {new_txt}')
        return '\n'.join(lines)
