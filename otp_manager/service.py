


from otp_manager.models import OTPVar_Enum, SMS_Template, SMSServiceName_Enum
import requests
from sms_ir import SmsIr #pip install smsir-python

def send_sms(template_obj:SMS_Template,phone_number,vars):

    ret = False
    
    if template_obj.service.sms_panel == SMSServiceName_Enum.SMS_IR:
        ret = sms_ir(template_obj,phone_number,vars)

    return ret



def sms_ir(template_obj:SMS_Template,phone_number,vars):

    api_key = template_obj.service.api_key
    linenumber = template_obj.service.line_number
    template_id = template_obj.template_id

    parameters = []
    for key,value in vars.items():
        parms = {"name":key,"value":value}
        parameters.append(parms)



    sms_ir = SmsIr(api_key,linenumber,)
    ret = sms_ir.send_verify_code(phone_number,template_id,parameters,)
    return ret.ok


SMS_IR_BULK_LIMIT = 100


def send_bulk_sms(service, phones, message):
    """Return a provider pack ID and ordered message IDs, or raise on an uncertain response."""
    response = requests.post(
        f'{SmsIr.ENDPOINT}/v1/send/bulk',
        headers={'X-API-KEY': service.api_key, 'Accept': 'application/json'},
        json={'lineNumber': int(service.line_number), 'messageText': message, 'mobiles': phones},
        timeout=(3, 12),
        allow_redirects=False,
    )
    if 400 <= response.status_code < 500 and response.status_code != 408:
        return '', None
    if not 200 <= response.status_code < 300:
        raise requests.RequestException('Unexpected SMS.ir HTTP response.')
    payload = response.json()
    if not isinstance(payload, dict) or type(payload.get('status')) is not int:
        raise ValueError('Missing SMS.ir response status.')
    if payload['status'] != 1:
        return '', None
    data = payload.get('data')
    ids = data.get('messageIds') if isinstance(data, dict) else None
    if not isinstance(ids, list) or len(ids) != len(phones):
        raise ValueError('SMS.ir response does not match the recipient count.')
    if any(value is not None and (type(value) is not int or not 0 <= value < 2**63) for value in ids):
        raise ValueError('Invalid SMS.ir message ID.')
    return str(data.get('packId') or '')[:64], ids


# api_key = "API_KEY"
# linenumber = "300790"
# number = "09135689040"
# message = "سلام"
# template_id = "859705"
# parameters = [
#     {"name": "CODE", "value": "1378"}
# ]
# sms_ir = SmsIr(api_key,linenumber,)
# # ret = sms_ir.send_sms(number,message,linenumber,)
# # #print(ret)
# a = sms_ir.get_line_numbers()
# #print(a.text)
# a = sms_ir.send_verify_code(number,template_id,parameters,)
# #print(a)
