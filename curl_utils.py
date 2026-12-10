import os.path
import platform
import shlex
import shutil
import subprocess
import tempfile
import urllib
from dataclasses import dataclass
from typing import Optional

from thread_utils import TaskWrapper, NoOpTaskWrapper
from utility import random_sleep


_windows_curl116_enabled = False


def configure_windows_curl116(enabled: bool):
    global _windows_curl116_enabled
    _windows_curl116_enabled = enabled


def curl116_command() -> list[str]:
    system = platform.system()
    if system != 'Linux' and not (system == 'Windows' and _windows_curl116_enabled):
        return []
    executable = shutil.which('curl-impersonate.exe' if system == 'Windows' else 'curl-impersonate')
    if executable:
        return [executable, '--compressed', '--impersonate', 'chrome116']
    if system == 'Linux':
        wrapper = shutil.which('curl_chrome116')
        if wrapper:
            return [wrapper]
    return []


def curl116_available() -> bool:
    return bool(curl116_command())


@dataclass
class CurlResult:
    success: bool
    http_status: Optional[int]
    return_code: int
    stdout: str
    stderr: str


def extract_binary_content(input_file, output_file, task_wrapper: TaskWrapper):
    with open(input_file, 'rb') as f:
        # Skip the headers by reading lines until we hit an empty line (which separates headers and body)
        while True:
            line = f.readline()
            if not line or line == b'\r\n' or line == b'\n':  # Empty line indicates end of headers
                break
            else:
                task_wrapper.trace(line)

        # Now, the remaining content is the body
        with open(output_file, 'wb') as out:
            # Write the rest of the file (binary data) directly to the output file
            out.write(f.read())


"""
This includes utility methods which will call a special version of CURL, that emulates Chrome
"""


def custom_curl_get(url, headers=None, download_file=None, task_wrapper: TaskWrapper = NoOpTaskWrapper(),
                    insecure: bool = False, header_file=None):
    """
    This is to call the custom CHROM based CURL as a GET command
    :param header_file:
    :param url:
    :param headers:
    :param download_file:
    :param task_wrapper:
    :return:
    """
    command = curl116_command()
    if not command:
        task_wrapper.error("Chrome 116 curl is disabled or unavailable.")
        return False
    command += [url, '-L', '--max-redirs', '5', '--connect-timeout', '10']
    if headers:
        for key, value in headers.items():
            command.extend(['-H', f'{key}: {value}'])

    if download_file:
        command.extend(['-o', download_file])

    if header_file is not None:
        command.extend(['-D', header_file])

    if insecure:
        command.extend(['-k'])

    if task_wrapper.can_trace():
        command_str = shlex.join(command)
        task_wrapper.trace(command_str)

    try:

        result = subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        if task_wrapper.can_trace():
            output_normal = result.stdout.decode('utf-8')
            output_error = result.stderr.decode('utf-8')

            task_wrapper.trace(f'Output: {output_normal}')
            task_wrapper.trace(f'Error: {output_error}')
            task_wrapper.trace(f'Return Code: {result.returncode}')

        ret_code = result.returncode

        if ret_code == 61:
            # Delay a bit...
            random_sleep(6, 3)
            return custom_curl_get_raw(url, headers, download_file, task_wrapper, insecure, header_file)

        return ret_code == 0
    except subprocess.CalledProcessError as e:
        task_wrapper.set_failure()
        task_wrapper.error(f"Error: {e}")
        return False


def adv_curl_get(url, headers=None, download_file=None, task_wrapper: TaskWrapper = NoOpTaskWrapper(),
                 insecure: bool = False, header_file=None) -> CurlResult:
    """
    This is to call the custom CHROM based CURL as a GET command
    :param header_file:
    :param url:
    :param headers:
    :param download_file:
    :param task_wrapper:
    :param insecure:
    :param header_file:
    :return:
    """
    command = curl116_command()
    if not command:
        return CurlResult(False, None, -1, '', 'Chrome 116 curl is disabled or unavailable.')

    command += [
        url,
        '-L', '--max-redirs', '5',
        '--connect-timeout', '10',
        '-sS',
        '--write-out', '%{http_code}'
    ]
    if headers:
        for key, value in headers.items():
            command.extend(['-H', f'{key}: {value}'])

    if download_file:
        command.extend(['-o', download_file])

    if header_file is not None:
        command.extend(['-D', header_file])

    if insecure:
        command.extend(['-k'])

    if task_wrapper.can_trace():
        task_wrapper.trace(shlex.join(command))

    try:

        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False
        )

        stdout = result.stdout.decode('utf-8').strip()
        stderr = result.stderr.decode('utf-8')

        http_status = None
        if stdout.isdigit():
            http_status = int(stdout)

        success = (
                result.returncode == 0 and
                http_status is not None and
                200 <= http_status < 300
        )

        if task_wrapper.can_trace():
            task_wrapper.trace(f'HTTP Status: {http_status}')
            task_wrapper.trace(f'Return Code: {result.returncode}')
            task_wrapper.trace(f'Stderr: {stderr}')

        return CurlResult(
            success=success,
            http_status=http_status,
            return_code=result.returncode,
            stdout=stdout,
            stderr=stderr
        )

    except Exception as e:
        task_wrapper.set_failure()
        task_wrapper.error(str(e))
        return CurlResult(False, None, -1, '', str(e))


def custom_curl_get_raw(url, headers=None, download_file=None, task_wrapper: TaskWrapper = NoOpTaskWrapper(),
                        insecure: bool = False, header_file=None):
    """
    This is to call the custom CHROM based CURL as a GET command
    :param insecure:
    :param header_file:
    :param url:
    :param headers:
    :param download_file:
    :param task_wrapper:
    :return:
    """
    command = curl116_command()
    if not command:
        task_wrapper.error("Chrome 116 curl is disabled or unavailable.")
        return False

    command += ['-i', url, '-L', '--max-redirs', '5', '--connect-timeout', '10']
    if headers:
        for key, value in headers.items():
            command.extend(['-H', f'{key}: {value}'])

    if insecure:
        command.extend(['-k'])

    command.extend(['--raw'])

    temp_file_path = None
    try:

        if header_file is not None:
            command.extend(['-D', header_file])

        # Get a temporary file path
        temp_file_path = tempfile.mktemp()
        command.extend(['-o', temp_file_path])

        if task_wrapper.can_trace():
            command_str = shlex.join(command)
            task_wrapper.trace(command_str)

        result = subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        if task_wrapper.can_trace():

            output_normal = result.stdout.decode('utf-8')
            output_error = result.stderr.decode('utf-8')

            task_wrapper.trace(f'Return Code: {result.returncode}')
            if output_error:
                task_wrapper.trace(f'Error: {output_error}')
            task_wrapper.trace(f'Output: {output_normal}')

        if os.path.exists(temp_file_path):
            extract_binary_content(temp_file_path, download_file, task_wrapper)

        return os.path.exists(download_file)
    except subprocess.CalledProcessError as e:
        task_wrapper.set_failure()
        task_wrapper.error(f"Error: {e}")
        return False
    finally:
        # Ensure the temporary file is deleted
        if os.path.exists(temp_file_path):
            os.remove(temp_file_path)


def custom_curl_headers(url, headers=None, download_file=None, task_wrapper: TaskWrapper = NoOpTaskWrapper()):
    """
    This is to call the custom CHROM based CURL as a GET command
    :param url:
    :param headers:
    :param download_file:
    :param task_wrapper:
    :return:
    """
    command = curl116_command()
    if not command:
        task_wrapper.error("Chrome 116 curl is disabled or unavailable.")
        return False

    command += [url, '-I', '-L', '--max-redirs', '5', '--connect-timeout', '10']
    if headers:
        for key, value in headers.items():
            command.extend(['-H', f'{key}: {value}'])

    if download_file:
        command.extend(['-o', download_file])

    if task_wrapper.can_trace():
        task_wrapper.trace(" ".join(command))

    try:
        if task_wrapper.can_trace():
            result = subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            output_normal = result.stdout.decode('utf-8')
            output_error = result.stderr.decode('utf-8')

            task_wrapper.trace(f'Output: {output_normal}')
            task_wrapper.trace(f'Error: {output_error}')
            task_wrapper.trace(f'Return Code: {result.returncode}')
        else:
            subprocess.run(command, check=True)

        return True
    except subprocess.CalledProcessError as e:
        task_wrapper.set_failure()
        task_wrapper.error(f"Error: {e}")
        return False


def dict_to_urlencoded(data: dict) -> str:
    return urllib.parse.urlencode(data)


def custom_curl_post(url, data: Optional[dict[str, str]], headers=None, download_file=None,
                     task_logger: TaskWrapper = None):
    """
    This is to call the custom CHROM based CURL as a POST command
    :param url:
    :param data:
    :param headers:
    :param download_file:
    :param task_logger:
    :return:
    """
    command = curl116_command()
    if not command:
        if task_logger is not None:
            task_logger.error("Chrome 116 curl is disabled or unavailable.")
        return False

    command += [url, '-L', '--max-redirs', '5', '--connect-timeout', '10']
    if headers:
        for key, value in headers.items():
            command.extend(['-H', f'{key}: {value}'])
    command.extend(['-H', f'Content-Type: application/x-www-form-urlencoded; charset=UTF-8'])

    command.extend(['-X', 'POST'])
    if data is not None:
        command.extend(['-d', dict_to_urlencoded(data)])

    if download_file:
        command.extend(['-o', download_file])

    try:
        subprocess.run(command, check=True)
        print("Download successful.")
        return True
    except subprocess.CalledProcessError as e:
        if task_logger is not None:
            task_logger.error(str(e))
        else:
            print(f"Error: {e}")
        return False


def read_temp_file(temp_file_path):
    try:
        with open(temp_file_path, 'r') as temp_file:
            file_content = temp_file.read()
            return file_content
    except IOError as e:
        print(f"Error: {e}")
        return None


def is_cloudflare_block(file_path) -> bool:
    """Return True if the downloaded file looks like a Cloudflare challenge/block page."""
    try:
        with open(file_path, 'r', errors='ignore') as f:
            head = f.read(4096)
        lower = head.lower()
        return '<title' in lower and 'cloudflare' in lower
    except OSError:
        return False


def read_header_file(header_file_path) -> dict[str, str]:
    headers = {'@HTTP_STATUS': '200'}
    with open(header_file_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("HTTP/"):
                # Split "HTTP/2 404 ..." and take just the status code
                parts = line.split()
                if len(parts) >= 2:
                    headers["@HTTP_STATUS"] = parts[1]
            if line and ":" in line:
                key, value = line.split(":", 1)
                headers[key.strip().lower()] = value.strip()
    return headers
