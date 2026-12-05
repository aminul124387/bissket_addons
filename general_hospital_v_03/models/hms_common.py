"""Shared selections and helpers for the hospital module."""
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import fields

# Service categories drive commission rules, discounts, insurance and dashboard grouping.
SERVICE_CATEGORIES = [
    ('opd', 'OPD / Consultation'),
    ('investigation', 'Investigation'),
    ('admission', 'Admission / Ward'),
    ('cabin', 'Cabin'),
    ('icu', 'ICU'),
    ('ccu', 'CCU'),
    ('procedure', 'Procedure / OT'),
    ('pharmacy', 'Pharmacy'),
    ('blood', 'Blood Bank'),
    ('optic', 'Optics'),
    ('ambulance', 'Ambulance'),
    ('other', 'Other Service'),
]

WARD_TYPES = [
    ('general', 'General Ward'),
    ('cabin', 'Cabin'),
    ('icu', 'ICU'),
    ('ccu', 'CCU'),
    ('hdu', 'HDU'),
    ('nicu', 'NICU'),
    ('picu', 'PICU'),
    ('emergency', 'Emergency'),
    ('isolation', 'Isolation'),
    ('recovery', 'Post-Op Recovery'),
]

# Which commission/dashboard category a bed rent belongs to.
WARD_TYPE_CATEGORY = {
    'icu': 'icu', 'nicu': 'icu', 'picu': 'icu', 'hdu': 'icu',
    'ccu': 'ccu',
    'cabin': 'cabin',
}

BILL_TYPES = [
    ('opd', 'OPD Consultation'),
    ('opd_service', 'OPD Service / Ticket'),
    ('investigation', 'Investigation'),
    ('admission', 'Admission (IPD)'),
    ('pharmacy', 'Pharmacy'),
    ('blood', 'Blood Bank'),
    ('optic', 'Optics'),
    ('ambulance', 'Ambulance'),
    ('other', 'Other'),
]

PAYMENT_METHODS = [
    ('cash', 'Cash'),
    ('card', 'Card'),
    ('mfs', 'MFS (bKash/Nagad/Rocket)'),
    ('bank', 'Bank / Cheque'),
]

BLOOD_GROUPS = [
    ('a+', 'A+'), ('a-', 'A-'), ('b+', 'B+'), ('b-', 'B-'),
    ('ab+', 'AB+'), ('ab-', 'AB-'), ('o+', 'O+'), ('o-', 'O-'),
]


def ward_category(ward_type):
    return WARD_TYPE_CATEGORY.get(ward_type, 'admission')


def period_range(env, period, date_from=None, date_to=None):
    """Return (start_utc, end_utc, start_date, end_date) for a period in the user's timezone.

    period: today | yesterday | week | month | year | custom
    """
    tz = pytz.timezone(env.user.tz or env.context.get('tz') or 'Asia/Dhaka')
    today = datetime.now(tz).date()
    if period == 'yesterday':
        start = end = today - timedelta(days=1)
    elif period == 'week':
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    elif period == 'month':
        start = today.replace(day=1)
        end = start + relativedelta(months=1, days=-1)
    elif period == 'year':
        start = today.replace(month=1, day=1)
        end = today.replace(month=12, day=31)
    elif period == 'custom' and date_from and date_to:
        start = fields.Date.to_date(date_from)
        end = fields.Date.to_date(date_to)
    else:
        start = end = today
    start_dt = tz.localize(datetime.combine(start, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
    end_dt = tz.localize(datetime.combine(end + timedelta(days=1), time.min)).astimezone(pytz.utc).replace(tzinfo=None)
    return start_dt, end_dt, start, end
