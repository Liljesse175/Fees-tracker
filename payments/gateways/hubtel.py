import base64
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from django.conf import settings


class HubtelError(Exception):
    """A Hubtel API request failed or returned an invalid response."""


def _request(method, path, payload=None, *, base_url=None):
    api_id = settings.HUBTEL_API_ID
    api_key = settings.HUBTEL_API_KEY
    if not api_id or not api_key:
        raise HubtelError('Hubtel is not configured. Set HUBTEL_API_ID and HUBTEL_API_KEY.')
    if base_url is None:
        base_url = (
            'https://developers.hubtel.com/sandbox/v1'
            if settings.HUBTEL_SANDBOX
            else 'https://payproxyapi.hubtel.com'
        )
    body = json.dumps(payload).encode('utf-8') if payload is not None else None
    token = base64.b64encode(f'{api_id}:{api_key}'.encode()).decode('ascii')
    request = Request(f'{base_url}{path}', data=body, method=method, headers={
        'Authorization': f'Basic {token}',
        'Accept': 'application/json',
        'Content-Type': 'application/json',
    })
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode('utf-8'))
    except HTTPError as error:
        response_code = ''
        message = ''
        try:
            error_data = json.loads(error.read().decode('utf-8'))
            if isinstance(error_data, dict):
                response_code = str(error_data.get('responseCode') or '')
                message = str(error_data.get('message') or '')
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
        details = f'Hubtel rejected the request (HTTP {error.code}'
        if response_code:
            details += f', response {response_code}'
        details += ').'
        if message:
            details += f' {message[:240]}'
        raise HubtelError(details) from error
    except (URLError, TimeoutError, OSError) as error:
        raise HubtelError('Could not connect to Hubtel. Check network access and try again.') from error
    except json.JSONDecodeError as error:
        raise HubtelError('Hubtel returned a response that was not valid JSON.') from error
    if not isinstance(result, dict):
        raise HubtelError('Hubtel returned an invalid response.')
    return result


def initialize_checkout(*, amount, description, callback_url, return_url, cancellation_url, reference, email, name):
    payload = {
        'totalAmount': float(amount),
        'description': description[:100],
        'callbackUrl': callback_url,
        'returnUrl': return_url,
        'cancellationUrl': cancellation_url,
        'merchantAccountNumber': settings.HUBTEL_COLLECTION_ACCOUNT,
        'clientReference': reference,
    }
    if email:
        payload['payeeEmail'] = email
    if name:
        payload['payeeName'] = name[:100]
    response = _request('POST', '/payproxyapi/items/initiate', payload)
    data = response.get('data') or {}
    checkout_url = data.get('checkoutUrl')
    parsed = urlparse(checkout_url or '')
    if response.get('responseCode') != '0000' or not checkout_url:
        raise HubtelError(response.get('message') or 'Hubtel could not start checkout.')
    if parsed.scheme != 'https' or not (parsed.hostname == 'pay.hubtel.com' or (parsed.hostname or '').endswith('.hubtel.com')):
        raise HubtelError('Hubtel returned an invalid checkout URL.')
    if data.get('clientReference') != reference:
        raise HubtelError('Hubtel returned a different payment reference.')
    return checkout_url


def get_transaction_status(reference):
    account = settings.HUBTEL_COLLECTION_ACCOUNT
    if not account:
        raise HubtelError('Set HUBTEL_COLLECTION_ACCOUNT before verifying Hubtel payments.')
    if settings.HUBTEL_SANDBOX:
        path = f'/api-txnstatus/transactions/{quote(account, safe="")}/status'
        base_url = None
    else:
        path = f'/transactions/{quote(account, safe="")}/status'
        base_url = 'https://api-txnstatus.hubtel.com'
    path += '?' + urlencode({'clientReference': reference})
    response = _request('GET', path, base_url=base_url)
    data = response.get('data') or response
    if response.get('responseCode') not in (None, '0000'):
        raise HubtelError(response.get('message') or 'Hubtel could not verify this payment.')
    return data
