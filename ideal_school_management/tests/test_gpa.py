from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import SchoolCommon


@tagged('post_install', '-at_install')
class TestGpa(SchoolCommon):
    """Bangladesh GPA 5.00 rules: grade bands, compulsory fail, 4th-subject bonus, combined papers."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ref = cls.env.ref
        cls.science_student = cls.env['ism.student'].create({
            'name': 'Science Student', 'class_id': cls.class_9.id, 'section_id': cls.section_9.id,
            'group': 'science', 'religion': 'islam', 'gender': 'male',
            'optional_subject_id': ref('ideal_school_management.subject_higher_math').id,
            'guardian_ids': [(6, 0, cls.guardians[0].ids)],
        })
        cls.exam = cls.env['ism.exam'].create({
            'name': 'GPA Test Exam', 'exam_type_id': ref('ideal_school_management.exam_type_half_yearly').id,
            'class_ids': [(6, 0, cls.class_9.ids)], 'date_start': cls.today, 'date_end': cls.today,
        })
        cls.exam.action_load_subjects()
        cls.exam.action_schedule()
        cls.result = cls.exam.result_ids.filtered(lambda r: r.student_id == cls.science_student)

    def _fill(self, percent, overrides=None):
        """Give every subject `percent` of its marks; overrides maps subject xmlid -> percent."""
        overrides = {self.env.ref('ideal_school_management.%s' % k).id: v for k, v in (overrides or {}).items()}
        for line in self.result.line_ids:
            p = overrides.get(line.subject_id.id, percent) / 100.0
            if line.has_parts:
                line.write({'cq_marks': round(line.cq_full * p), 'mcq_marks': round(line.mcq_full * p),
                            'practical_marks': round(line.practical_full * p)})
            else:
                line.marks = round(line.full_marks * p)

    def test_subjects_follow_group_religion_and_optional(self):
        subjects = self.result.line_ids.subject_id
        ref = self.env.ref
        self.assertIn(ref('ideal_school_management.subject_physics'), subjects)
        self.assertNotIn(ref('ideal_school_management.subject_accounting'), subjects, 'business subject for science')
        self.assertIn(ref('ideal_school_management.subject_islam'), subjects)
        self.assertNotIn(ref('ideal_school_management.subject_hindu'), subjects, 'other religion subject')
        optional = self.result.line_ids.filtered('is_optional')
        self.assertEqual(optional.subject_id, ref('ideal_school_management.subject_higher_math'))

    def test_grade_bands(self):
        Grade = self.env['ism.grade']
        for percent, name, gp in [(80, 'A+', 5.0), (79.5, 'A', 4.0), (60, 'A-', 3.5), (50, 'B', 3.0),
                                  (40, 'C', 2.0), (33, 'D', 1.0), (32, 'F', 0.0)]:
            grade = Grade._for_percent(percent)
            self.assertEqual((grade.name, grade.gpa), (name, gp), percent)

    def test_all_a_plus_is_gpa_5(self):
        self._fill(90)
        self.assertEqual(self.result.result, 'pass')
        self.assertEqual(self.result.gpa, 5.0)
        self.assertEqual(self.result.grade_id.name, 'A+')

    def test_fail_in_compulsory_subject_gives_zero(self):
        self._fill(90, {'subject_physics': 20})
        self.assertEqual(self.result.result, 'fail')
        self.assertEqual(self.result.gpa, 0.0)
        self.assertEqual(self.result.grade_id.name, 'F')
        self.assertEqual(self.result.failed_subjects, 1)

    def test_component_pass_mark(self):
        """CQ / MCQ / practical each have a pass mark: total 60%+ but MCQ below pass fails the subject."""
        self._fill(75)
        line = self.result.line_ids.filtered(lambda l: l.subject_id == self.env.ref('ideal_school_management.subject_math'))
        line.write({'cq_marks': 70, 'mcq_marks': 5})
        self.assertFalse(line.passed)
        self.assertEqual(self.result.result, 'fail')

    def test_fourth_subject_bonus_and_its_failure(self):
        self._fill(65)  # A- (3.5) everywhere
        base = self.result.gpa_without_optional
        self.assertEqual(base, 3.5)
        self.assertAlmostEqual(self.result.gpa, 3.5 + 1.5 / self._compulsory_count(), places=2)
        # Failing the 4th subject never fails the student, it just gives no bonus.
        self._fill(65, {'subject_higher_math': 10})
        self.assertEqual(self.result.result, 'pass')
        self.assertEqual(self.result.gpa, 3.5)

    def _compulsory_count(self):
        return len([u for u in self.result._gpa_units() if not u['optional']])

    def test_bonus_capped_at_5(self):
        self._fill(95)
        self.assertEqual(self.result.gpa, 5.0)

    def test_combined_papers_count_once(self):
        """Bangla 1st + 2nd paper are one subject: 80 + 70 out of 200 = 75% = A (4.0)."""
        self._fill(90, {'subject_bangla_1': 80, 'subject_bangla_2': 70})
        bangla = [u for u in self.result._gpa_units()
                  if self.env.ref('ideal_school_management.subject_bangla_1') in u['lines'].subject_id][0]
        self.assertEqual(len(bangla['lines']), 2)
        self.assertEqual(bangla['grade'].name, 'A')

    def test_absent_fails_and_publish_locks_marks(self):
        self._fill(90)
        self.exam.action_start_marking()
        line = self.result.line_ids[0]
        line.is_absent = True
        self.assertEqual(line.obtained_marks, 0)
        self.assertEqual(self.result.result, 'fail')
        line.is_absent = False
        self.exam.action_publish()
        self.assertEqual(self.exam.state, 'published')
        self.assertEqual(self.result.position, 1)
        with self.assertRaises(UserError):
            line.marks = 10
