import pytest

from djmoney.contrib.exchange.models import ExchangeBackend, Rate, get_default_backend_name
from djmoney.money import Money
from tests.testapp.models import InheritorModel, ModelWithDefaultAsInt, quote_cost_calls, quote_price_calls


@pytest.fixture
def paired_default_calls():
    """Resets the call logs of the dynamic paired defaults and hands them to the test."""
    quote_price_calls.clear()
    quote_cost_calls.clear()
    yield quote_price_calls, quote_cost_calls
    quote_price_calls.clear()
    quote_cost_calls.clear()


@pytest.fixture
def m2m_object():
    return ModelWithDefaultAsInt.objects.create(money=Money(100, "USD"))


@pytest.fixture
def backend():
    return ExchangeBackend.objects.create(name=get_default_backend_name(), base_currency="USD")


@pytest.fixture
def autoconversion(backend, settings):
    settings.AUTO_CONVERT_MONEY = True
    Rate.objects.create(currency="EUR", value="0.88", backend=backend)


@pytest.fixture
def concrete_instance(m2m_object):
    instance = InheritorModel.objects.create()
    instance.m2m_field.add(m2m_object)
    return instance


pytest_plugins = "pytester"
