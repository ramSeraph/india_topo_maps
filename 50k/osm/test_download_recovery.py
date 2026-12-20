import importlib.util
from contextlib import chdir
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import requests

SCRIPT = Path(__file__).with_name('scrape_unavailable.py')
spec = importlib.util.spec_from_file_location('scraper', SCRIPT)
scraper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scraper)


def response(body, content_type='text/html; charset=utf-8'):
    result = requests.Response()
    result.status_code = 200
    result._content = body.encode()
    result.headers['Content-Type'] = content_type
    return result


def form(token):
    return response(f'<form id="masterform"><input type="hidden" name="__VIEWSTATE" value="{token}"></form>')


class SessionRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(directory))
        Path('data/cookies').mkdir(parents=True)
        Path('data/index_50k.geojson').write_text('{"features":[{"properties":{"id":"53N_9"}}]}')
        self.saved = Path('data/cookies/saved_cookies.test.pkl')
        self.other = Path('data/cookies/saved_cookies.other.pkl')
        self.other.write_bytes(b'other')
        self.output = Path('data/raw/53N_9.pdf')
        self.client = self.enterContext(patch.object(scraper, 'session'))
        self.client.cookies = requests.cookies.RequestsCookieJar()
        self.login = self.enterContext(patch.object(scraper, 'login_wrap', side_effect=self.sign_in))
        self.enterContext(patch.object(scraper, 'get_captcha_from_page', return_value='ABCDEF'))

    def sign_in(self, phone_num, password, otp_from_pb):
        self.assertFalse(self.client.cookies)
        self.assertFalse(self.saved.exists())
        self.assertEqual(self.other.read_bytes(), b'other')
        self.client.cookies.set('session', 'active')
        self.saved.write_bytes(b'saved')

    def test_login_form_instead_of_pdf_restarts_only_current_sheet(self):
        self.client.get.side_effect = [form('first'), form('old'), form('new')]
        self.client.post.side_effect = [
            form('first-confirm'), response('%PDF-first', 'application/pdf'),
            form('old-confirm'), response('<form action="./Login.aspx" id="masterform"></form>', 'text/html'),
            form('new-confirm'), response('%PDF-new', 'application/octet-stream'),
        ]
        with patch.object(scraper, 'get_tile_infos', return_value=[{'id': '62B_1'}, {'id': '53N_9'}]):
            scraper.scrape('test', 'password', True)
        self.assertEqual(self.login.call_args_list, [call('test', 'password', True)] * 2)
        posts = [c.kwargs['data'] for c in self.client.post.call_args_list]
        self.assertEqual([data['ctl00$ContentPlaceHolder1$txtSheetNumber'] for data in posts],
                         ['62B/1'] * 2 + ['53N/9'] * 4)
        self.assertEqual(posts[-1]['__VIEWSTATE'], 'new-confirm')
        self.assertEqual(self.output.read_bytes(), b'%PDF-new')
        self.assertTrue(self.saved.exists())
        self.assertFalse(Path('failed.html').exists())

    def test_login_redirect_at_start_or_first_post(self):
        for stage in ('get', 'post'):
            with self.subTest(stage=stage):
                self.client.reset_mock()
                login_page = response('Sign in')
                login_page.url = scraper.base_url + 'Login.aspx?ReturnUrl=%2FFreeMapSpecification.aspx'
                self.client.get.return_value = login_page if stage == 'get' else form('first')
                self.client.post.return_value = login_page
                with self.assertRaises(scraper.SessionExpired):
                    scraper.download_tile('53N_9')
                self.assertEqual(self.client.post.call_count, int(stage == 'post'))

    def test_second_login_page_stops_and_discards_invalid_cookies(self):
        self.client.get.return_value = response('<form action="/Login.aspx"></form>')
        with self.assertRaisesRegex(scraper.SessionExpired, '53N_9'):
            scraper.scrape('test', 'password', False)
        self.assertEqual(self.login.call_count, 2)
        self.assertEqual(self.client.get.call_count, 2)
        self.assertFalse(self.client.cookies)
        self.assertFalse(self.saved.exists())
        self.assertEqual(self.other.read_bytes(), b'other')
        self.assertFalse(self.output.exists())
        self.assertFalse(Path(str(self.output) + '.unavailable').exists())

    def test_failed_reauthentication_propagates_without_more_attempts(self):
        self.client.get.return_value = response('<form action="./Login.aspx"></form>')
        self.login.side_effect = [None, RuntimeError('login failed')]
        with self.assertRaisesRegex(RuntimeError, 'login failed'):
            scraper.scrape('test', 'password', True)
        self.assertEqual(self.login.call_count, 2)
        self.client.get.assert_called_once()

    def test_unrecognized_html_is_not_saved_as_a_pdf_or_retried(self):
        self.client.get.return_value = form('start')
        self.client.post.side_effect = [form('confirm'), response('<html>Maintenance</html>', 'text/html')]
        with self.assertRaisesRegex(Exception, 'Expected pdf got html'):
            scraper.scrape('test', 'password', False)
        self.login.assert_called_once()
        self.assertFalse(self.output.exists())

    def test_login_link_on_unavailable_page_does_not_trigger_login(self):
        self.client.get.return_value = form('start')
        self.client.post.side_effect = [
            form('confirm'),
            response('<a href="Login.aspx">Sign in</a>'
                     '<span id="ContentPlaceHolder1_lblSheetNotExist">Sheet Number is not available.</span>'),
        ]
        scraper.scrape('test', 'password', False)
        self.login.assert_called_once()
        self.assertTrue(Path(str(self.output) + '.unavailable').exists())


class RecoveryTests(unittest.TestCase):
    def test_failed_post_restarts_with_fresh_form_and_captcha(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / '52G_7.pdf'
            client = Mock()
            client.get.side_effect = [form('old'), form('new')]
            client.post.side_effect = [form('captcha-old'), requests.exceptions.ProxyError(),
                                       form('captcha-new'), response('%PDF-test', 'application/pdf')]
            with patch.object(scraper, 'session', client), patch.object(scraper, 'get_file_name', return_value=str(output)), \
                    patch.object(scraper, 'get_captcha_from_page', side_effect=['ABCDEF', 'GHIJKL']) as captcha, \
                    patch.object(scraper.time, 'sleep') as sleep:
                scraper.download_tile_wrap({'id': '52G_7'})
            self.assertEqual(output.read_bytes(), b'%PDF-test')
            self.assertEqual(client.get.call_count, 2)
            self.assertEqual(captcha.call_count, 2)
            self.assertEqual([c.kwargs['data']['__VIEWSTATE'] for c in client.post.call_args_list],
                             ['old', 'captcha-old', 'new', 'captcha-new'])
            self.assertEqual(client.post.call_args_list[-1].kwargs['data']['ctl00$ContentPlaceHolder1$txtCaptchaMtr'], 'GHIJKL')
            for c in client.get.call_args_list + client.post.call_args_list:
                self.assertEqual(c.kwargs['timeout'], scraper.REQUEST_TIMEOUT)
            sleep.assert_called_once_with(5)

    def test_persistent_proxy_failure_stops_with_original_error(self):
        error = requests.exceptions.ProxyError('unreachable')
        with patch.object(scraper, 'download_tile', side_effect=error) as download, patch.object(scraper.time, 'sleep') as sleep:
            with self.assertRaises(requests.exceptions.ProxyError) as caught:
                scraper.download_tile_wrap({'id': '52G_7'})
        self.assertIs(caught.exception, error)
        self.assertEqual(download.call_count, 5)
        self.assertEqual(sleep.call_args_list, [call(5), call(10), call(20), call(40)])

    def test_network_and_captcha_budgets_are_separate(self):
        failures = [Exception('Captcha Failed'), requests.Timeout(),
                    requests.exceptions.ChunkedEncodingError(), None]
        with patch.object(scraper, 'MAX_CAPTCHA_ATTEMPTS', 2), \
                patch.object(scraper, 'download_tile', side_effect=failures) as download, patch.object(scraper.time, 'sleep'):
            scraper.download_tile_wrap({'id': '52G_7'})
        self.assertEqual(download.call_count, 4)

    def test_only_transient_http_errors_are_retried(self):
        for status in (403, 404, 429, 502, 503, 504):
            with self.subTest(status=status):
                resp = response('error')
                resp.status_code = status
                error = requests.HTTPError(response=resp)
                with patch.object(scraper, 'download_tile', side_effect=[error, None]) as download, patch.object(scraper.time, 'sleep'):
                    if status in scraper.RETRYABLE_HTTP_STATUS:
                        scraper.download_tile_wrap({'id': '52G_7'})
                        self.assertEqual(download.call_count, 2)
                    else:
                        with self.assertRaises(requests.HTTPError):
                            scraper.download_tile_wrap({'id': '52G_7'})
                        self.assertEqual(download.call_count, 1)

    def test_permanent_errors_do_not_retry(self):
        for error in (Exception('Limit Crossed'), ValueError('bad form'), requests.exceptions.SSLError()):
            with self.subTest(error=type(error).__name__):
                with patch.object(scraper, 'download_tile', side_effect=error) as download, patch.object(scraper.time, 'sleep') as sleep:
                    with self.assertRaises(type(error)):
                        scraper.download_tile_wrap({'id': '52G_7'})
                self.assertEqual(download.call_count, 1)
                sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
