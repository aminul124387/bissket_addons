import io
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
import xlsxwriter

PERIODS = {'today': 'Today', 'week': 'This Week', 'month': 'This Month', 'custom': 'Custom'}


class MadrashaDashboard(models.AbstractModel):
    _name = 'madrasha.dashboard'
    _description = 'Madrasha Dashboard'

    # ------------------------------------------------------------------
    # Filters
    # ------------------------------------------------------------------
    @api.model
    def get_filter_options(self):
        return {
            'student_types': self.env['madrasha.student.type'].search_read([], ['name', 'color']),
            'classes': self.env['madrasha.class'].search_read([], ['name', 'student_type_id', 'subject_ids']),
            'subjects': self.env['madrasha.subject'].search_read([], ['name', 'class_ids']),
            'can_see_fees': self.env.user.has_group('al_ishra_madrasha.group_madrasha_accountant'),
            'company': self.env.company.name,
            'fee_list_view_id': self.env.ref('al_ishra_madrasha.view_madrasha_fee_invoice_list').id,
        }

    def _int(self, value):
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @api.model
    def _get_range(self, filters):
        today = fields.Date.context_today(self)
        period = filters.get('period') or 'today'
        if period == 'week':
            week_start = self._int(self.env['ir.config_parameter'].sudo().get_param('al_ishra_madrasha.week_start', 5))
            start = today - timedelta(days=(today.weekday() - week_start) % 7)
            end = start + timedelta(days=6)
        elif period == 'month':
            start = today.replace(day=1)
            end = start + relativedelta(months=1, days=-1)
        elif period == 'custom' and filters.get('date_from') and filters.get('date_to'):
            start = fields.Date.to_date(filters['date_from'])
            end = fields.Date.to_date(filters['date_to'])
            if end < start:
                start, end = end, start
        else:
            period, start, end = 'today', today, today
        return period, start, end

    def _scope(self, filters):
        """Domains for students, attendance lines and invoices from the type/class/subject filters."""
        type_id = self._int(filters.get('student_type_id'))
        class_id = self._int(filters.get('class_id'))
        subject_id = self._int(filters.get('subject_id'))
        student_dom = [('state', '=', 'active')]
        line_dom = []
        move_dom = [('student_id', '!=', False), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted')]
        class_dom = []
        if type_id:
            student_dom.append(('student_type_id', '=', type_id))
            line_dom.append(('student_type_id', '=', type_id))
            move_dom.append(('madrasha_student_type_id', '=', type_id))
            class_dom.append(('student_type_id', '=', type_id))
        if class_id:
            student_dom.append(('class_id', '=', class_id))
            line_dom.append(('class_id', '=', class_id))
            move_dom.append(('madrasha_class_id', '=', class_id))
            class_dom.append(('id', '=', class_id))
        if subject_id:
            line_dom.append(('subject_id', '=', subject_id))
            class_dom.append(('subject_ids', 'in', subject_id))
            student_dom.append(('class_id.subject_ids', 'in', subject_id))
        return student_dom, line_dom, move_dom, class_dom

    @staticmethod
    def _rate(present, total):
        return round(present * 100.0 / total, 1) if total else 0.0

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    @api.model
    def get_dashboard_data(self, filters=None):
        filters = filters or {}
        period, start, end = self._get_range(filters)
        student_dom, line_dom, move_dom, class_dom = self._scope(filters)
        can_see_fees = self.env.user.has_group('al_ishra_madrasha.group_madrasha_accountant')

        Student = self.env['madrasha.student']
        Line = self.env['madrasha.attendance.line']
        TLine = self.env['madrasha.teacher.attendance.line']
        date_dom = [('date', '>=', start), ('date', '<=', end)]

        # Student attendance by class / status
        att = {}
        for klass, status, n in Line._read_group(line_dom + date_dom, ['class_id', 'status'], ['__count']):
            att.setdefault(klass.id, {})[status] = n
        totals = {s: sum(c.get(s, 0) for c in att.values()) for s in ('present', 'late', 'absent', 'leave')}
        total_marks = sum(totals.values())

        students_by_class = dict(
            (c.id, n) for c, n in Student._read_group(student_dom, ['class_id'], ['__count']))

        # Fees
        fees_by_class = {}
        fee_totals = {'billed': 0.0, 'collected': 0.0, 'due': 0.0, 'outstanding': 0.0}
        fee_by_category = []
        if can_see_fees:
            Move = self.env['account.move']
            period_move_dom = move_dom + [('invoice_date', '>=', start), ('invoice_date', '<=', end)]
            for klass, total, residual in Move._read_group(
                    period_move_dom, ['madrasha_class_id'], ['amount_total:sum', 'amount_residual:sum']):
                fees_by_class[klass.id] = {'billed': total, 'collected': total - residual, 'due': residual}
                fee_totals['billed'] += total
                fee_totals['collected'] += total - residual
                fee_totals['due'] += residual
            fee_totals['outstanding'] = sum(
                r[0] for r in Move._read_group(move_dom, [], ['amount_residual:sum']) if r[0])
            categories = dict(self.env['account.move']._fields['madrasha_fee_category'].selection)
            for category, total, residual in Move._read_group(
                    period_move_dom, ['madrasha_fee_category'], ['amount_total:sum', 'amount_residual:sum']):
                fee_by_category.append({
                    'category': categories.get(category, _('Other')),
                    'billed': total, 'collected': total - residual, 'due': residual,
                })

        # Class rows
        classes = self.env['madrasha.class'].search(class_dom)
        class_rows = []
        for klass in classes:
            c = att.get(klass.id, {})
            marks = sum(c.values())
            fees = fees_by_class.get(klass.id, {})
            class_rows.append({
                'id': klass.id,
                'name': klass.name,
                'student_type': klass.student_type_id.name,
                'student_type_id': klass.student_type_id.id,
                'teacher': klass.class_teacher_id.name or '',
                'students': students_by_class.get(klass.id, 0),
                'present': c.get('present', 0),
                'late': c.get('late', 0),
                'absent': c.get('absent', 0),
                'leave': c.get('leave', 0),
                'rate': self._rate(c.get('present', 0) + c.get('late', 0), marks),
                'billed': fees.get('billed', 0.0),
                'collected': fees.get('collected', 0.0),
                'due': fees.get('due', 0.0),
            })

        # Student type cards
        type_rows = []
        for stype in self.env['madrasha.student.type'].search([]):
            rows = [r for r in class_rows if r['student_type_id'] == stype.id]
            if not rows and self._int(filters.get('student_type_id')) not in (0, stype.id):
                continue
            present = sum(r['present'] + r['late'] for r in rows)
            marks = sum(r['present'] + r['late'] + r['absent'] + r['leave'] for r in rows)
            type_rows.append({
                'id': stype.id, 'name': stype.name, 'color': stype.color,
                'students': sum(r['students'] for r in rows),
                'classes': len(rows),
                'present': present,
                'absent': sum(r['absent'] for r in rows),
                'rate': self._rate(present, marks),
            })

        # Daily trend (max 31 days; for "today" show the last 7 days)
        trend_start = start if period != 'today' else end - timedelta(days=6)
        trend_start = max(trend_start, end - timedelta(days=30))
        daily = {}
        for day, status, n in Line._read_group(
                line_dom + [('date', '>=', trend_start), ('date', '<=', end)], ['date:day', 'status'], ['__count']):
            daily.setdefault(day, {})[status] = n
        trend = []
        day = trend_start
        while day <= end:
            c = daily.get(day, {})
            marks = sum(c.values())
            trend.append({
                'date': fields.Date.to_string(day), 'label': day.strftime('%d %b'),
                'present': c.get('present', 0) + c.get('late', 0), 'absent': c.get('absent', 0),
                'rate': self._rate(c.get('present', 0) + c.get('late', 0), marks), 'has_data': bool(marks),
            })
            day += timedelta(days=1)

        # Teachers
        teacher_dom = [('state', '!=', 'resigned')]
        subject_id = self._int(filters.get('subject_id'))
        if subject_id:
            teacher_dom.append(('subject_ids', 'in', subject_id))
        if self._int(filters.get('class_id')):
            teacher_dom.append(('class_ids', 'in', self._int(filters.get('class_id'))))
        teachers = self.env['madrasha.teacher'].search(teacher_dom)
        tatt = {}
        for teacher, status, n in TLine._read_group(
                [('teacher_id', 'in', teachers.ids)] + date_dom, ['teacher_id', 'status'], ['__count']):
            tatt.setdefault(teacher.id, {})[status] = n
        teacher_rows = []
        for teacher in teachers:
            c = tatt.get(teacher.id, {})
            present = c.get('present', 0) + c.get('late', 0) + c.get('half_day', 0)
            teacher_rows.append({
                'id': teacher.id, 'name': teacher.name, 'designation': teacher.designation or '',
                'subjects': ', '.join(teacher.subject_ids.mapped('name')),
                'present': present, 'late': c.get('late', 0), 'absent': c.get('absent', 0),
                'leave': c.get('leave', 0), 'rate': self._rate(present, sum(c.values())),
            })
        t_present = sum(r['present'] for r in teacher_rows)
        t_marks = sum(sum(c.values()) for c in tatt.values())

        # Top absentees
        absentees = []
        for student, n in Line._read_group(line_dom + date_dom + [('status', '=', 'absent')], ['student_id'],
                                           ['__count'], order='__count desc', limit=8):
            absentees.append({'id': student.id, 'name': student.name, 'class': student.class_id.name,
                              'phone': student.guardian_phone or '', 'absent': n})

        # Admissions, notices, holidays, exams
        today = fields.Date.context_today(self)
        admission_dom = [('application_date', '>=', start), ('application_date', '<=', end)]
        if self._int(filters.get('class_id')):
            admission_dom.append(('class_id', '=', self._int(filters.get('class_id'))))
        if self._int(filters.get('student_type_id')):
            admission_dom.append(('student_type_id', '=', self._int(filters.get('student_type_id'))))
        Admission = self.env['madrasha.admission']
        notices = self.env['madrasha.notice'].search([('state', '=', 'published'), ('date', '<=', today), '|',
                                                      ('expiry_date', '=', False), ('expiry_date', '>=', today)],
                                                     limit=6)
        holidays = self.env['madrasha.holiday'].search([('date_end', '>=', today)], limit=6)
        exams = self.env['madrasha.exam'].search([('date_end', '>=', today), ('state', 'not in', ('cancel', 'published'))],
                                                 limit=5)

        return {
            'period': period,
            'period_label': _(PERIODS[period]),
            'date_from': fields.Date.to_string(start),
            'date_to': fields.Date.to_string(end),
            'can_see_fees': can_see_fees,
            'currency': {
                'symbol': self.env.company.currency_id.symbol,
                'position': self.env.company.currency_id.position,
            },
            'kpis': {
                'students': Student.search_count(student_dom),
                'new_students': Student.search_count(student_dom + [('admission_date', '>=', start),
                                                                    ('admission_date', '<=', end)]),
                'applications': Admission.search_count(admission_dom),
                'pending_applications': Admission.search_count([('state', 'in', ('draft', 'submitted', 'approved'))]),
                'teachers': len(teachers),
                'present': totals['present'] + totals['late'],
                'late': totals['late'],
                'absent': totals['absent'],
                'leave': totals['leave'],
                'attendance_rate': self._rate(totals['present'] + totals['late'], total_marks),
                'teacher_present': t_present,
                'teacher_absent': sum(r['absent'] for r in teacher_rows),
                'teacher_rate': self._rate(t_present, t_marks),
                'upcoming_exams': len(exams),
                **fee_totals,
            },
            'types': type_rows,
            'classes': class_rows,
            'trend': trend,
            'teachers': teacher_rows,
            'absentees': absentees,
            'fee_by_category': fee_by_category,
            'notices': [{'id': n.id, 'name': n.name, 'date': fields.Date.to_string(n.date), 'priority': n.priority,
                         'content': n.content or ''} for n in notices],
            'holidays': [{'id': h.id, 'name': h.name, 'date_start': fields.Date.to_string(h.date_start),
                          'date_end': fields.Date.to_string(h.date_end), 'hijri': h.hijri_label or '',
                          'closure': h.is_closure,
                          'type': dict(h._fields['holiday_type'].selection).get(h.holiday_type)} for h in holidays],
            'exams': [{'id': e.id, 'name': e.name, 'date_start': fields.Date.to_string(e.date_start),
                       'date_end': fields.Date.to_string(e.date_end)} for e in exams],
        }

    # ------------------------------------------------------------------
    # Excel export
    # ------------------------------------------------------------------
    @api.model
    def get_xlsx(self, filters=None):
        filters = filters or {}
        data = self.get_dashboard_data(filters)
        start = fields.Date.to_date(data['date_from'])
        end = fields.Date.to_date(data['date_to'])
        student_dom, line_dom, move_dom, _class_dom = self._scope(filters)

        out = io.BytesIO()
        wb = xlsxwriter.Workbook(out, {'in_memory': True})
        title = wb.add_format({'bold': True, 'font_size': 15, 'font_color': '#0B6E4F'})
        head = wb.add_format({'bold': True, 'bg_color': '#0B6E4F', 'font_color': '#FFFFFF', 'border': 1,
                              'text_wrap': True, 'valign': 'vcenter'})
        cell = wb.add_format({'border': 1})
        num = wb.add_format({'border': 1, 'num_format': '#,##0.00'})
        pct = wb.add_format({'border': 1, 'num_format': '0.0"%"'})
        bold = wb.add_format({'bold': True})

        def table(ws, row, headers, rows, formats=None, widths=None):
            for col, h in enumerate(headers):
                ws.write(row, col, h, head)
                if widths:
                    ws.set_column(col, col, widths[col])
            for r, values in enumerate(rows, start=row + 1):
                for col, value in enumerate(values):
                    ws.write(r, col, value, (formats or {}).get(col, cell))
            return row + len(rows) + 2

        names = {}
        for key, model in (('student_type_id', 'madrasha.student.type'), ('class_id', 'madrasha.class'),
                           ('subject_id', 'madrasha.subject')):
            rec_id = self._int(filters.get(key))
            names[key] = self.env[model].browse(rec_id).name if rec_id else _('All')

        # Summary
        ws = wb.add_worksheet(_('Summary'))
        ws.write(0, 0, '%s - %s' % (self.env.company.name, _('Madrasha Dashboard')), title)
        info = [
            (_('Period'), '%s (%s to %s)' % (data['period_label'], data['date_from'], data['date_to'])),
            (_('Student Type'), names['student_type_id']),
            (_('Class'), names['class_id']),
            (_('Subject'), names['subject_id']),
            (_('Printed on'), fields.Datetime.to_string(fields.Datetime.now())),
        ]
        for i, (k, v) in enumerate(info, start=2):
            ws.write(i, 0, k, bold)
            ws.write(i, 1, v)
        k = data['kpis']
        rows = [
            (_('Active students'), k['students']), (_('New students in period'), k['new_students']),
            (_('Admission applications in period'), k['applications']),
            (_('Pending applications'), k['pending_applications']), (_('Teachers'), k['teachers']),
            (_('Student present marks'), k['present']), (_('Student late marks'), k['late']),
            (_('Student absent marks'), k['absent']), (_('Student leave marks'), k['leave']),
            (_('Student attendance %'), k['attendance_rate']), (_('Teacher present'), k['teacher_present']),
            (_('Teacher absent'), k['teacher_absent']), (_('Teacher attendance %'), k['teacher_rate']),
        ]
        if data['can_see_fees']:
            rows += [(_('Fees billed'), k['billed']), (_('Fees collected'), k['collected']),
                     (_('Fees due (period)'), k['due']), (_('Total outstanding'), k['outstanding'])]
        table(ws, 8, [_('Indicator'), _('Value')], rows, widths=[34, 40])

        # Student types
        ws = wb.add_worksheet(_('Student Types'))
        table(ws, 0, [_('Student Type'), _('Classes'), _('Students'), _('Present'), _('Absent'), _('Attendance %')],
              [(t['name'], t['classes'], t['students'], t['present'], t['absent'], t['rate']) for t in data['types']],
              formats={5: pct}, widths=[26, 10, 10, 10, 10, 14])

        # Classes
        ws = wb.add_worksheet(_('Classes'))
        headers = [_('Class'), _('Student Type'), _('Class Teacher'), _('Students'), _('Present'), _('Late'),
                   _('Absent'), _('Leave'), _('Attendance %')]
        widths = [24, 20, 22, 10, 10, 8, 10, 8, 14]
        formats = {8: pct}
        if data['can_see_fees']:
            headers += [_('Billed'), _('Collected'), _('Due')]
            widths += [14, 14, 14]
            formats.update({9: num, 10: num, 11: num})
        rows = []
        for r in data['classes']:
            values = [r['name'], r['student_type'], r['teacher'], r['students'], r['present'], r['late'],
                      r['absent'], r['leave'], r['rate']]
            if data['can_see_fees']:
                values += [r['billed'], r['collected'], r['due']]
            rows.append(values)
        table(ws, 0, headers, rows, formats=formats, widths=widths)

        # Student attendance summary
        Line = self.env['madrasha.attendance.line']
        per_student = {}
        for student, status, n in Line._read_group(line_dom + [('date', '>=', start), ('date', '<=', end)],
                                                   ['student_id', 'status'], ['__count']):
            per_student.setdefault(student.id, {})[status] = n
        students = self.env['madrasha.student'].search(student_dom)
        rows = []
        for s in students:
            c = per_student.get(s.id, {})
            present = c.get('present', 0) + c.get('late', 0)
            rows.append((s.registration_no, s.roll_no, s.name, s.student_type_id.name, s.class_id.name,
                         s.section_id.name or '', s.guardian_phone or '', c.get('present', 0), c.get('late', 0),
                         c.get('absent', 0), c.get('leave', 0), self._rate(present, sum(c.values()))))
        ws = wb.add_worksheet(_('Student Attendance'))
        table(ws, 0, [_('Reg. No.'), _('Roll'), _('Student'), _('Student Type'), _('Class'), _('Section'),
                      _('Guardian Phone'), _('Present'), _('Late'), _('Absent'), _('Leave'), _('Attendance %')],
              rows, formats={11: pct}, widths=[14, 6, 26, 18, 20, 10, 16, 9, 7, 9, 7, 13])

        # Daily attendance detail
        lines = Line.search(line_dom + [('date', '>=', start), ('date', '<=', end)], order='date, class_id, roll_no')
        status_label = dict(Line._fields['status'].selection)
        session_label = dict(self.env['madrasha.attendance.sheet']._fields['session'].selection)
        ws = wb.add_worksheet(_('Attendance Detail'))
        table(ws, 0, [_('Date'), _('Class'), _('Section'), _('Subject'), _('Session'), _('Roll'), _('Student'),
                      _('Status'), _('Teacher'), _('Remark')],
              [(fields.Date.to_string(l.date), l.class_id.name, l.section_id.name or '', l.subject_id.name or _('Daily'),
                session_label.get(l.session, ''), l.roll_no, l.student_id.name, status_label.get(l.status),
                l.teacher_id.name or '', l.remark or '') for l in lines],
              widths=[11, 20, 10, 18, 16, 6, 26, 10, 22, 20])

        # Teacher attendance
        ws = wb.add_worksheet(_('Teacher Attendance'))
        table(ws, 0, [_('Teacher'), _('Designation'), _('Subjects'), _('Present'), _('Late'), _('Absent'),
                      _('Leave'), _('Attendance %')],
              [(t['name'], t['designation'], t['subjects'], t['present'], t['late'], t['absent'], t['leave'],
                t['rate']) for t in data['teachers']],
              formats={7: pct}, widths=[24, 20, 34, 9, 7, 9, 7, 13])

        # Fees
        if data['can_see_fees']:
            moves = self.env['account.move'].search(
                move_dom + [('invoice_date', '>=', start), ('invoice_date', '<=', end)], order='invoice_date, name')
            categories = dict(self.env['account.move']._fields['madrasha_fee_category'].selection)
            payment_label = dict(self.env['account.move']._fields['payment_state'].selection)
            ws = wb.add_worksheet(_('Fees'))
            table(ws, 0, [_('Invoice'), _('Date'), _('Reg. No.'), _('Student'), _('Class'), _('Category'),
                          _('Fee Month'), _('Total'), _('Paid'), _('Due'), _('Status')],
                  [(m.name, fields.Date.to_string(m.invoice_date), m.student_id.registration_no, m.student_id.name,
                    m.madrasha_class_id.name or '', categories.get(m.madrasha_fee_category, ''),
                    m.fee_month.strftime('%B %Y') if m.fee_month else '', m.amount_total,
                    m.amount_total - m.amount_residual, m.amount_residual, payment_label.get(m.payment_state))
                   for m in moves],
                  formats={7: num, 8: num, 9: num}, widths=[18, 11, 14, 26, 20, 16, 14, 12, 12, 12, 14])

        # Admissions
        adm_dom = [('application_date', '>=', start), ('application_date', '<=', end)]
        if self._int(filters.get('class_id')):
            adm_dom.append(('class_id', '=', self._int(filters.get('class_id'))))
        if self._int(filters.get('student_type_id')):
            adm_dom.append(('student_type_id', '=', self._int(filters.get('student_type_id'))))
        admissions = self.env['madrasha.admission'].search(adm_dom)
        state_label = dict(self.env['madrasha.admission']._fields['state'].selection)
        ws = wb.add_worksheet(_('Admissions'))
        table(ws, 0, [_('Application'), _('Date'), _('Applicant'), _('Student Type'), _('Class'),
                      _('Guardian Phone'), _('Status')],
              [(a.name, fields.Date.to_string(a.application_date), a.student_name, a.student_type_id.name,
                a.class_id.name, a.guardian_phone, state_label.get(a.state)) for a in admissions],
              widths=[16, 11, 26, 18, 20, 16, 12])

        wb.close()
        return out.getvalue()
