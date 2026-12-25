from django import template

register = template.Library()
PERSIAN_DIGITS = str.maketrans('0123456789,.', '۰۱۲۳۴۵۶۷۸۹٬٫')


@register.filter
def dashboard_digits(value):
    return str(value).translate(PERSIAN_DIGITS)
