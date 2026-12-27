"""Esempi delle regole Python di resilience.yml: `ruleid` deve dare un rilievo, `ok` no."""
import random
import time
import urllib.request

import aiohttp
import httpx
import requests
import tenacity


def calls(url, options):
    # ruleid: no-timeout-python-requests
    requests.get(url)
    # ruleid: no-timeout-python-requests
    requests.post(url, json={}, timeout=None)
    # ruleid: no-timeout-python-requests
    requests.delete(url, timeout=None)
    # ok: no-timeout-python-requests
    requests.get(url, timeout=(3, 10))
    # ok: no-timeout-python-requests
    requests.get(url, **options)
    session = requests.Session()
    # ruleid: no-timeout-python-requests
    session.put(url, data="x")
    # ruleid: no-timeout-python-requests
    session.get(url, timeout=None)
    # ok: no-timeout-python-requests
    session.put(url, data="x", timeout=5)
    # ruleid: no-timeout-python-urlopen
    urllib.request.urlopen(url)
    # ok: no-timeout-python-urlopen
    urllib.request.urlopen(url, timeout=5)
    # ruleid: no-timeout-python-httpx
    httpx.get(url, timeout=None)
    # ok: no-timeout-python-httpx
    httpx.get(url, timeout=5)
    # ruleid: no-timeout-python-aiohttp
    aiohttp.ClientSession()
    # ruleid: no-timeout-python-aiohttp
    aiohttp.ClientSession(timeout=None)
    # ok: no-timeout-python-aiohttp
    aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))


def forever(send):
    # ruleid: unbounded-retry-python-loop
    while True:
        try:
            return send()
        except ConnectionError:
            time.sleep(1)


def bounded(send):
    attempt = 0
    # ok: unbounded-retry-python-loop
    while True:
        try:
            return send()
        except ConnectionError as error:
            attempt += 1
            if attempt == 5:
                raise RuntimeError("fornitore non raggiungibile") from error
            time.sleep(random.uniform(0, min(30, 2 ** attempt)))


def drain(queue, handle, log):
    # ok: unbounded-retry-python-loop
    while True:
        try:
            item = queue.get()
            if item is None:
                break
            handle(item)
        except ValueError as error:
            log.error("messaggio scartato", exc_info=error)


def ask():
    # ok: unbounded-retry-python-loop
    while True:
        try:
            return int(input("Quanti? "))
        except ValueError:
            print("Serve un numero")


def consumer(queue, handle, log):
    # ok: unbounded-retry-python-loop
    while True:
        try:
            handle(queue.get())
        except ValueError as error:
            log.error("messaggio scartato", exc_info=error)


# ruleid: unbounded-retry-python-tenacity
@tenacity.retry
def without_stop(send):
    return send()


# ok: unbounded-retry-python-tenacity
@tenacity.retry(stop=tenacity.stop_after_attempt(5), wait=tenacity.wait_random_exponential(max=30))
def with_stop(send):
    return send()


def errors(url, log):
    # ruleid: unhandled-error-python-swallowed
    try:
        requests.post(url, timeout=5)
    except requests.RequestException:
        pass
    # ruleid: unhandled-error-python-swallowed
    try:
        requests.post(url, timeout=5)
    except (ValueError, requests.RequestException) as error:
        pass
    # ok: unhandled-error-python-swallowed
    try:
        log.flush()
    except FileNotFoundError:
        pass
    # ok: unhandled-error-python-swallowed
    try:
        requests.post(url, timeout=5)
    except requests.RequestException as error:
        log.warning("invio non riuscito", exc_info=error)
        raise
    # ruleid: unhandled-error-python-status
    requests.get(url, timeout=5).json()
    response = requests.get(url, timeout=5)
    response.raise_for_status()
    # ok: unhandled-error-python-status
    return response.json()


def unchecked(url):
    response = requests.get(url, timeout=5)
    # ruleid: unhandled-error-python-status
    return response.json()


def checked(url):
    response = httpx.get(url, timeout=5)
    if response.status_code != 200:
        return None
    # ok: unhandled-error-python-status
    return response.json()
