from datetime import datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

from .meeting import to_local

PERIODS = {'today': 'Today', 'week': 'This Week', 'month': 'This Month', 'year': 'This Year', 'custom': 'Custom'}


class IsmDashboard(models.AbstractModel):
    _name = 'ism.dashboard'
    _description = 'School Dashboard'

    @api.model
    def get_filter_options(self):
        return {
            'classes': self.env['ism.class'].search_read([], ['name']),
            'sections': self.env['ism.section'].search_read([], ['display_name', 'class_id']),
            'can_see_fees': self.env.user.has_group('ideal_school_management.group_school_office'),
            'company': self.env.company.name,
            'eiin': self.env.company.ism_eiin or '',
            'name_bn': self.env.company.ism_name_bn or '',
        }

    @staticmethod
    def _int(value):
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _rate(part, total):
        return round(part * 100.0 / total, 1) if total else 0.0

    @api.model
    def _get_range(self, filters):
        today = fields.Date.context_today(self)
        period = filters.get('period') or 'today'
        if period == 'week':
            week_start = self._int(self.env['ir.config_parameter'].sudo().get_param(
                'ideal_school_management.week_start', 5))
            start = today - timedelta(days=(today.weekday() - week_start) % 7)
            end = start + timedelta(days=6)
        elif period == 'month':
            start = today.replace(day=1)
            end = start + relativedelta(months=1, days=-1)
        elif period == 'year':
            year = self.env['ism.academic.year']._get_current()
            start, end = (year.date_start, year.date_end) if year else (today.replace(month=1, day=1),
                                                                        today.replace(month=12, day=31))
        elif period == 'custom' and filters.get('date_from') and filters.get('date_to'):
            start = fields.Date.to_date(filters['date_from'])
            end = fields.Date.to_date(filters['date_to'])
            if end < start:
                start, end = end, start
        else:
            period, start, end = 'today', today, today
        return period, start, end

    def _scope(self, filters):
        class_id = self._int(filters.get('class_id'))
        section_id = self._int(filters.get('section_id'))
        student, line, move, klass = [('state', '=', 'active')], [('state', '=', 'done')], \
            [('ism_student_id', '!=', False), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted')], []
        homework = []
        if class_id:
            student.append(('class_id', '=', class_id))
            line.append(('class_id', '=', class_id))
            move.append(('ism_class_id', '=', class_id))
            klass.append(('id', '=', class_id))
            homework.append(('class_id', '=', class_id))
        if section_id:
            student.append(('section_id', '=', section_id))
            line.append(('section_id', '=', section_id))
            move.append(('ism_section_id', '=', section_id))
            homework.append(('section_id', 'in', [section_id, False]))
        return student, line, move, klass, homework

    @api.model
    def get_dashboard_data(self, filters=None):
        filters = filters or {}
        period, start, end = self._get_range(filters)
        student_dom, line_dom, move_dom, class_dom, homework_dom = self._scope(filters)
        can_see_fees = self.env.user.has_group('ideal_school_management.group_school_office')
        today = fields.Date.context_today(self)
        date_dom = [('date', '>=', start), ('date', '<=', end)]
        roll_call = [('subject_id', '=', False)]

        Student = self.env['ism.student']
        Line = self.env['ism.attendance.line']
        TLine = self.env['ism.teacher.attendance.line']

        # Students
        students_total = Student.search_count(student_dom)
        gender = dict(Student._read_group(student_dom, ['gender'], ['__count']))

        # Attendance by section / status (roll call only)
        att_by_section = {}
        totals = {'present': 0, 'late': 0, 'absent': 0, 'leave': 0}
        for section, status, n in Line._read_group(line_dom + date_dom + roll_call, ['section_id', 'status'],
                                                   ['__count']):
            att_by_section.setdefault(section.id, {})[status] = n
            totals[status] = totals.get(status, 0) + n
        marks = sum(totals.values())

        # Teacher attendance
        tatt = dict(TLine._read_group([('state', '=', 'done')] + date_dom, ['status'], ['__count']))
        t_present = tatt.get('present', 0) + tatt.get('late', 0) + tatt.get('half_day', 0)

        # Fees
        fees = {'billed': 0.0, 'collected': 0.0, 'due': 0.0, 'outstanding': 0.0}
        fees_by_section, fee_categories = {}, []
        if can_see_fees:
            Move = self.env['account.move']
            period_dom = move_dom + [('invoice_date', '>=', start), ('invoice_date', '<=', end)]
            for section, total, residual in Move._read_group(period_dom, ['ism_section_id'],
                                                             ['amount_total:sum', 'amount_residual:sum']):
                fees_by_section[section.id] = residual
                fees['billed'] += total
                fees['collected'] += total - residual
                fees['due'] += residual
            fees['outstanding'] = Move._read_group(move_dom, [], ['amount_residual:sum'])[0][0] or 0.0
            labels = dict(Move._fields['ism_fee_category'].selection)
            for category, total, residual in Move._read_group(period_dom, ['ism_fee_category'],
                                                              ['amount_total:sum', 'amount_residual:sum']):
                fee_categories.append({'name': labels.get(category, _('Other')), 'billed': total,
                                       'collected': total - residual, 'due': residual})

        # Section rows
        students_by_section = {s.id: n for s, n in Student._read_group(student_dom, ['section_id'], ['__count'])}
        sections = self.env['ism.section'].search(
            [('class_id', 'in', self.env['ism.class'].search(class_dom).ids)]
            + ([('id', '=', self._int(filters['section_id']))] if self._int(filters.get('section_id')) else []))
        section_rows = []
        for section in sections:
            c = att_by_section.get(section.id, {})
            section_rows.append({
                'id': section.id, 'class_id': section.class_id.id, 'name': section.display_name,
                'teacher': section.teacher_id.name or '',
                'students': students_by_section.get(section.id, 0),
                'present': c.get('present', 0) + c.get('late', 0), 'absent': c.get('absent', 0),
                'rate': self._rate(c.get('present', 0) + c.get('late', 0), sum(c.values())),
                'taken': bool(c), 'due': fees_by_section.get(section.id, 0.0),
            })

        # Attendance trend (max 31 days; "today" shows the last 7 days)
        trend_start = max(start if period != 'today' else end - timedelta(days=6), end - timedelta(days=30))
        daily = {}
        for day, status, n in Line._read_group(
                line_dom + roll_call + [('date', '>=', trend_start), ('date', '<=', end)],
                ['date:day', 'status'], ['__count']):
            daily.setdefault(day, {})[status] = n
        trend, day = [], trend_start
        while day <= end:
            c = daily.get(day, {})
            total = sum(c.values())
            trend.append({'date': fields.Date.to_string(day), 'label': day.strftime('%d %b'),
                          'rate': self._rate(c.get('present', 0) + c.get('late', 0), total), 'has_data': bool(total)})
            day += timedelta(days=1)

        # Exams
        Exam = self.env['ism.exam']
        exam_class_dom = [('class_ids', 'in', self._int(filters['class_id']))] if self._int(filters.get('class_id')) else []
        upcoming = Exam.search(exam_class_dom + [('date_end', '>=', today), ('state', 'in', ('draft', 'scheduled', 'marking'))],
                               order='date_start', limit=5)
        published = Exam.search(exam_class_dom + [('state', '=', 'published')], order='publish_date desc', limit=4)

        # Admissions
        Admission = self.env['ism.admission']
        adm_dom = [('class_id', '=', self._int(filters['class_id']))] if self._int(filters.get('class_id')) else []
        pipeline = dict(Admission._read_group(adm_dom + [('state', 'not in', ('enrolled', 'rejected'))],
                                              ['state'], ['__count']))
        applications = Admission.search_count(adm_dom + [('application_date', '>=', start),
                                                         ('application_date', '<=', end)])
        admitted = Admission.search_count(adm_dom + [('state', '=', 'enrolled'), ('application_date', '>=', start),
                                                     ('application_date', '<=', end)])

        # Meetings in the period
        Meeting = self.env['ism.meeting']
        tz_start = datetime.combine(start, time.min) - timedelta(hours=6)
        tz_end = datetime.combine(end, time.max) - timedelta(hours=6)
        meeting_dom = [('start', '>=', tz_start), ('start', '<=', tz_end)]
        if self._int(filters.get('class_id')):
            meeting_dom.append(('student_id.class_id', '=', self._int(filters['class_id'])))
        meetings = Meeting.search(meeting_dom + [('state', 'in', ('requested', 'confirmed'))], order='start', limit=6)
        meeting_requests = Meeting.search_count([('state', '=', 'requested')])

        # Homework
        Homework = self.env['ism.homework']
        open_homework = Homework.search(homework_dom + [('state', '=', 'assigned')], order='due_date', limit=6)
        pending_submissions = sum(Homework.search(homework_dom + [('state', '=', 'assigned')]).mapped('pending_count'))

        # Certificates
        Certificate = self.env['ism.certificate']
        cert_requests = Certificate.search_count([('state', '=', 'requested')])
        cert_issued = Certificate.search_count([('state', '=', 'issued'), ('issue_date', '>=', start),
                                                ('issue_date', '<=', end)])

        currency = self.env.company.currency_id
        return {
            'period': period, 'period_label': _(PERIODS[period]),
            'date_from': fields.Date.to_string(start), 'date_to': fields.Date.to_string(end),
            'can_see_fees': can_see_fees,
            'currency': {'symbol': currency.symbol, 'position': currency.position},
            'kpis': {
                'students': students_total,
                'boys': gender.get('male', 0), 'girls': gender.get('female', 0),
                'teachers': self.env['ism.teacher'].search_count([('state', '!=', 'resigned')]),
                'attendance_rate': self._rate(totals['present'] + totals['late'], marks),
                'present': totals['present'] + totals['late'], 'absent': totals['absent'], 'leave': totals['leave'],
                'attendance_marked': marks,
                'teacher_rate': self._rate(t_present, sum(tatt.values())),
                'teacher_absent': tatt.get('absent', 0),
                'applications': applications, 'admitted': admitted,
                'pending_admissions': sum(pipeline.values()),
                'meeting_requests': meeting_requests, 'meetings': len(meetings),
                'homework_open': len(open_homework), 'pending_submissions': pending_submissions,
                'certificate_requests': cert_requests, 'certificates_issued': cert_issued,
                'upcoming_exams': len(upcoming),
                **fees,
            },
            'fee_categories': fee_categories,
            'sections': section_rows,
            'trend': trend,
            'pipeline': [{'state': s, 'label': dict(Admission._fields['state'].selection)[s], 'count': pipeline.get(s, 0)}
                         for s in ('submitted', 'test', 'selected', 'waiting')],
            'upcoming_exams': [{'id': e.id, 'name': e.name, 'type': e.exam_type_id.name,
                                'date': e.date_start.strftime('%d %b'), 'state': e.state,
                                'classes': ', '.join(e.class_ids.mapped('name'))} for e in upcoming],
            'published_exams': [{'id': e.id, 'name': e.name, 'pass_rate': e.pass_rate, 'gpa5': e.gpa5_count,
                                 'students': e.result_count} for e in published],
            'meetings': [{'id': m.id, 'name': m.name, 'student': m.student_id.name, 'teacher': m.teacher_id.name,
                          'guardian': m.guardian_id.name, 'state': m.state,
                          'when': to_local(self.env, m.start).strftime('%d %b, %I:%M %p')} for m in meetings],
            'homework': [{'id': h.id, 'name': h.name, 'subject': h.subject_id.name,
                          'where': h.section_id.display_name or h.class_id.name,
                          'due': h.due_date.strftime('%d %b'), 'overdue': h.due_date < today,
                          'rate': h.submission_rate, 'pending': h.pending_count} for h in open_homework],
        }
