from odoo import fields

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


class SchoolCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('ideal_school_management.group_school_manager')
        cls.env.user.tz = 'Asia/Dhaka'
        cls.today = fields.Date.context_today(cls.env.user)
        ref = cls.env.ref
        cls.class_6 = ref('ideal_school_management.class_6')
        cls.class_9 = ref('ideal_school_management.class_9')
        cls.teacher = cls.env['ism.teacher'].create({'name': 'Test Teacher', 'mobile': '01711999001',
                                                     'email': 'teacher@example.com'})
        cls.section_6a = cls.env['ism.section'].create({'name': 'TA', 'class_id': cls.class_6.id, 'shift': 'morning',
                                                        'version': 'bangla', 'teacher_id': cls.teacher.id})
        cls.section_9 = cls.env['ism.section'].create({'name': 'TS', 'class_id': cls.class_9.id, 'shift': 'morning',
                                                       'version': 'bangla'})
        cls.guardians = cls.env['ism.guardian'].create([{
            'name': 'Guardian %s' % i, 'relation': 'father', 'mobile': '0171300000%s' % i,
            'email': 'guardian%s@example.com' % i,
        } for i in range(3)])
        cls.students = cls.env['ism.student'].create([{
            'name': 'Student %s' % i, 'class_id': cls.class_6.id, 'section_id': cls.section_6a.id,
            'gender': 'male' if i % 2 == 0 else 'female', 'religion': 'islam',
            'date_of_birth': cls.today.replace(year=cls.today.year - 11, month=3, day=1 + i),
            'guardian_ids': [(6, 0, cls.guardians[i].ids)],
        } for i in range(3)])
