import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from urllib.request import urlopen

import pytest
from playwright.sync_api import APIRequestContext, BrowserContext, Locator, Page, expect


BASE_URL = os.environ.get("BASE_URL", "http://localhost:3000").rstrip("/")
PASSWORD = "AccountTest123!"
expect.set_options(timeout=10_000)


@pytest.fixture(scope="session")
def base_url():
    return BASE_URL


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {**browser_context_args, "base_url": BASE_URL, "locale": "en-US"}


@pytest.fixture(scope="session", autouse=True)
def record_environment(browser, browser_channel, record_testsuite_property):
    for key, value in {
        "python": platform.python_version(),
        "playwright": version("playwright"),
        "pytest": version("pytest"),
        "browser_version": browser.version,
        "browser_channel": browser_channel or "bundled",
        "base_url": BASE_URL,
    }.items():
        record_testsuite_property(key, value)


@pytest.fixture(autouse=True)
def prepare_test(context: BrowserContext, request, record_property):
    context.set_default_timeout(10_000)
    context.set_default_navigation_timeout(30_000)
    context.add_cookies([
        {"name": "welcomebanner_status", "value": "dismiss", "url": BASE_URL},
        {"name": "cookieconsent_status", "value": "dismiss", "url": BASE_URL},
    ])
    case_id = request.node.function.__name__.removeprefix("test_").replace("_", "-")
    owner = "Кочуров Сергей"
    record_property("case_id", case_id)
    record_property("owner", owner)
    record_property("description", request.node.function.__doc__ or case_id)


@pytest.fixture
def api(context: BrowserContext) -> APIRequestContext:
    return context.request


def unique_email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}@example.test"


def fill_registration(page: Page, email: str, password: str, repeat: str | None = None):
    with page.expect_response(lambda r: "/api/SecurityQuestions/" in r.url and r.ok):
        page.goto("/#/register")
    page.locator("#emailControl").fill(email)
    page.locator("#passwordControl").fill(password)
    page.locator("#repeatPasswordControl").fill(password if repeat is None else repeat)
    page.locator("#securityQuestionControl").focus()
    page.locator("#securityQuestionControl").press("Enter")
    expect(page.get_by_role("option").first).to_be_visible()
    page.get_by_role("option").first.click()
    page.locator("#securityAnswerControl").fill("playwright-answer")


def register_in_ui(page: Page, email: str, password: str = PASSWORD):
    fill_registration(page, email, password)
    page.locator("#registerButton").click()
    expect(page).to_have_url(re.compile(r"#/login$"))


def create_account(api: APIRequestContext) -> dict[str, str]:
    account = {"email": unique_email("account"), "password": PASSWORD}
    response = api.post(f"{BASE_URL}/api/Users/", data=account)
    assert response.status == 201, f"Создание учебного аккаунта: HTTP {response.status}"
    return account


def login_in_ui(page: Page, account: dict[str, str]):
    page.goto("/#/login")
    page.locator("#email").fill(account["email"])
    page.locator("#password").fill(account["password"])
    page.locator("#loginButton").click()
    expect(page).to_have_url(re.compile(r"#/search$"))


def expect_login_rejected(page: Page, account: dict[str, str]):
    page.goto("/#/login")
    page.locator("#email").fill(account["email"])
    page.locator("#password").fill(account["password"])
    page.locator("#loginButton").click()
    expect(page.locator('main [role="alert"]')).to_have_text(re.compile(r"\S"))
    expect(page).to_have_url(re.compile(r"#/login$"))


def logout_in_ui(page: Page):
    page.locator("#navbarAccount").click()
    page.locator("#navbarLogoutButton").click()
    page.locator("#navbarAccount").click()
    expect(page.locator("#navbarLoginButton")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#navbarLoginButton")).to_be_hidden()


def open_change_password(page: Page):
    page.goto("/#/privacy-security/change-password")
    expect(page.locator("#password-form")).to_be_visible()


def fill_change_password(page: Page, current: str, new: str):
    page.locator("#currentPassword").fill(current)
    page.locator("#newPassword").fill(new)
    page.locator("#newPasswordRepeat").fill(new)
    page.locator("#changeButton").click()


def field_error(page: Page, selector: str) -> Locator:
    return page.locator("mat-form-field").filter(has=page.locator(selector)).locator("mat-error")


def captcha_answer(expression: str) -> str:
    match = re.fullmatch(r"(\d+)([+*\-])(\d+)([+*\-])(\d+)", re.sub(r"\s+", "", expression))
    if not match:
        raise ValueError(f"Неожиданный формат учебной CAPTCHA: {expression!r}")
    numbers = [int(match[1]), int(match[3]), int(match[5])]
    operators = [match[2], match[4]]
    index = 0
    while index < len(operators):
        if operators[index] == "*":
            numbers[index:index + 2] = [numbers[index] * numbers[index + 1]]
            operators.pop(index)
        else:
            index += 1
    result = numbers[0]
    for operator, number in zip(operators, numbers[1:]):
        result = result + number if operator == "+" else result - number
    return str(result)


def prepare_feedback(page: Page):
    page.goto("/#/contact")
    expect(page.locator("#captcha")).to_contain_text(re.compile(r"\d+[+*\-]\d+[+*\-]\d+"))
    answer = captcha_answer(page.locator("#captcha").inner_text())
    page.locator("#rating input").focus()
    page.locator("#rating input").press("End")
    page.locator("#captchaControl").fill(answer)


def submit_feedback(page: Page, comment: str):
    page.locator("#comment").fill(comment)
    expect(page.locator("#submitButton")).to_be_enabled()
    page.locator("#submitButton").click()
    expect(page.locator("#comment")).to_have_value("")
    expect(page.locator("mat-snack-bar-container").last).to_contain_text(
        re.compile(r"Thank you.*feedback", re.IGNORECASE)
    )


@pytest.mark.sergey
class TestAccount:
    def test_reg_1(self, page: Page):
        """reg-1: регистрация с корректными данными позволяет войти в созданный аккаунт."""
        account = {"email": unique_email("reg1"), "password": PASSWORD}
        register_in_ui(page, account["email"], account["password"])
        login_in_ui(page, account)
        page.locator("#navbarAccount").click()
        expect(page.locator("#navbarLogoutButton")).to_be_visible()

    def test_reg_2(self, page: Page):
        """reg-2: пустая форма заблокирована, у обязательного email показана ошибка."""
        page.goto("/#/register")
        expect(page.locator("#registerButton")).to_be_disabled()
        page.locator("#emailControl").focus()
        page.locator("#passwordControl").focus()
        expect(field_error(page, "#emailControl")).to_have_text(re.compile(r"\S"))

    def test_reg_3(self, page: Page):
        """reg-3: разные пароли блокируют регистрацию и вызывают ошибку подтверждения."""
        fill_registration(page, unique_email("reg3"), PASSWORD, "AnotherPass123!")
        expect(page.locator("#registerButton")).to_be_disabled()
        expect(field_error(page, "#repeatPasswordControl")).to_have_text(re.compile(r"\S"))

    def test_reg_4(self, page: Page):
        """reg-4: повторная регистрация с уже занятым email отклоняется."""
        email = unique_email("reg4")
        register_in_ui(page, email)
        fill_registration(page, email, PASSWORD)
        page.locator("#registerButton").click()
        expect(page.locator('main [role="alert"]')).to_have_text(re.compile(r"\S"))
        expect(page).to_have_url(re.compile(r"#/register$"))

    def test_reg_5(self, page: Page):
        """reg-5: некорректный email и пароль из трёх символов вызывают ошибки обоих полей."""
        fill_registration(page, "not-an-email", "abc", "abc")
        expect(page.locator("#registerButton")).to_be_disabled()
        expect(field_error(page, "#emailControl")).to_have_text(re.compile(r"\S"))
        expect(field_error(page, "#passwordControl")).to_have_text(re.compile(r"\S"))

    def test_feedback_1(self, page: Page, api: APIRequestContext):
        """feedback-1: авторизованный пользователь отправляет отзыв и видит подтверждение."""
        login_in_ui(page, create_account(api))
        prepare_feedback(page)
        submit_feedback(page, "Authenticated functional feedback")

    def test_feedback_2(self, page: Page):
        """feedback-2: гость отправляет анонимный отзыв и видит подтверждение."""
        prepare_feedback(page)
        expect(page.get_by_role("textbox", name="Field with the name of the author", exact=True)).to_have_value("anonymous")
        submit_feedback(page, "Anonymous functional feedback")

    def test_login_1(self, page: Page, api: APIRequestContext):
        """login-1: корректные email и пароль открывают каталог и меню выхода."""
        login_in_ui(page, create_account(api))
        page.locator("#navbarAccount").click()
        expect(page.locator("#navbarLogoutButton")).to_be_visible()

    def test_login_2(self, page: Page, api: APIRequestContext):
        """login-2: неизвестный email при пароле существующего аккаунта не позволяет войти."""
        account = create_account(api)
        expect_login_rejected(page, {**account, "email": "wrong-" + account["email"]})

    def test_login_3(self, page: Page, api: APIRequestContext):
        """login-3: после выхода в меню аккаунта снова доступен вход."""
        login_in_ui(page, create_account(api))
        logout_in_ui(page)

    def test_change_1(self, page: Page, api: APIRequestContext):
        """change-1: приложение принимает текущий пароль в качестве нового."""
        account = create_account(api)
        login_in_ui(page, account)
        open_change_password(page)
        fill_change_password(page, account["password"], account["password"])
        expect(page.locator('main [role="status"]')).to_contain_text(re.compile(r"password.*changed", re.IGNORECASE))
        logout_in_ui(page)
        login_in_ui(page, account)

    def test_change_2(self, page: Page, api: APIRequestContext):
        """change-2: неверный текущий пароль отклоняется, действующий пароль сохраняется."""
        account = create_account(api)
        new_password = "NewAccount123!"
        login_in_ui(page, account)
        open_change_password(page)
        fill_change_password(page, "WrongCurrent123!", new_password)
        expect(page.locator('main [role="alert"]')).to_have_text(re.compile(r"\S"))
        logout_in_ui(page)
        expect_login_rejected(page, {**account, "password": new_password})
        login_in_ui(page, account)

    def test_change_3(self, page: Page, api: APIRequestContext):
        """change-3: после смены пароля новый позволяет войти, а старый отклоняется."""
        account = create_account(api)
        new_password = "NewAccount123!"
        login_in_ui(page, account)
        open_change_password(page)
        fill_change_password(page, account["password"], new_password)
        expect(page.locator('main [role="status"]')).to_contain_text(re.compile(r"password.*changed", re.IGNORECASE))
        logout_in_ui(page)
        login_in_ui(page, {**account, "password": new_password})
        logout_in_ui(page)
        expect_login_rejected(page, account)

    def test_feedback_3(self, page: Page, api: APIRequestContext):
        """feedback-3: пустой комментарий блокирует отправку при заполненных рейтинге и CAPTCHA."""
        login_in_ui(page, create_account(api))
        prepare_feedback(page)
        page.locator("#comment").focus()
        page.locator("#captchaControl").focus()
        expect(page.locator("#submitButton")).to_be_disabled()
        expect(field_error(page, "#comment")).to_have_text(re.compile(r"\S"))


def run_recorded_suite(run_name: str, browser_channel: str | None = None) -> int:
    """Запустить pytest и сохранить отдельный каталог результатов без перезаписи."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", run_name):
        raise ValueError("Имя прогона должно состоять из букв, цифр, точек, дефисов и подчёркиваний")
    test_root = Path(__file__).resolve().parent
    output = test_root.parent / "results" / run_name
    if output.exists():
        raise FileExistsError(f"Результаты {run_name} уже существуют. Выберите новое имя.")
    deadline = time.monotonic() + 30
    app_version = None
    while time.monotonic() < deadline:
        try:
            with urlopen(f"{BASE_URL}/rest/admin/application-version", timeout=1) as response:
                app_version = json.load(response)["version"]
            break
        except (OSError, ValueError, KeyError):
            time.sleep(0.5)
    if not app_version:
        raise RuntimeError(f"Juice Shop не готов по адресу {BASE_URL}. Запустите контейнер.")
    output.mkdir(parents=True)
    command = [
        sys.executable, "-m", "pytest", "test_account.py",
        f"--output={output / 'artifacts'}",
        f"--html={output / 'report.html'}", "--self-contained-html",
        f"--junitxml={output / 'junit.xml'}",
    ]
    if browser_channel:
        command.extend(["--browser-channel", browser_channel])
    started = datetime.now(timezone.utc).isoformat()
    result = subprocess.run(
        command, cwd=test_root, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
    )
    (output / "console.log").write_text(result.stdout, encoding="utf-8")
    summary = {
        "id": run_name, "startedAt": started,
        "finishedAt": datetime.now(timezone.utc).isoformat(), "exitCode": result.returncode,
        "command": f"python test_account.py --run-name {run_name}" + (f" --browser-channel {browser_channel}" if browser_channel else ""),
        "cwd": "ui-tests", "baseURL": BASE_URL, "juiceShop": app_version,
        "python": platform.python_version(), "platform": platform.platform(),
        "playwright": version("playwright"), "pytest": version("pytest"),
        "browser": "chromium", "browser_channel": browser_channel or "bundled", "retries": 0,
    }
    junit = output / "junit.xml"
    if junit.exists():
        suites = list(ET.parse(junit).getroot().iter("testsuite"))
        stats = {key: sum(int(s.get(key, "0")) for s in suites) for key in ("tests", "failures", "errors", "skipped")}
        stats["passed"] = stats["tests"] - stats["failures"] - stats["errors"] - stats["skipped"]
        stats["duration"] = sum(float(s.get("time", "0")) for s in suites)
        summary["stats"] = stats
        summary["environment"] = {
            p.get("name"): p.get("value")
            for suite in suites for p in suite.findall("./properties/property")
        }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result.stdout, end="")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return result.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Запуск 14 тестов с сохранением результатов")
    parser.add_argument("--run-name", default=datetime.now().strftime("python-%Y%m%d-%H%M%S"))
    parser.add_argument("--browser-channel", help="Например msedge для установленного Microsoft Edge")
    args = parser.parse_args()
    try:
        sys.exit(run_recorded_suite(args.run_name, args.browser_channel))
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
