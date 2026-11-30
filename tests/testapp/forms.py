"""
Created on May 15, 2011

@author: jake
"""

from django import forms

from djmoney.forms import MoneyField

from .models import (
    ModelWithCallableCurrencyChoices,
    ModelWithCallableDefault,
    ModelWithCallableDefaultAndDefaultCurrency,
    ModelWithCallableDefaultCurrency,
    ModelWithDefaultAsString,
    ModelWithDefaultPrecision,
    ModelWithPairedCallableDefaults,
    ModelWithValidation,
    ModelWithVanillaMoneyField,
    NullMoneyFieldModel,
    PositiveValidatedMoneyModel,
    PreciseModel,
    SimpleModel,
    ValidatedMoneyModel,
    get_quote_cost_default,
    get_quote_price_default,
)


class MoneyForm(forms.Form):
    money = MoneyField(currency_choices=[("SEK", "Swedish Krona")], max_value=1000, min_value=2)


class MoneyFormMultipleCurrencies(forms.Form):
    money = MoneyField(currency_choices=[("SEK", "Swedish Krona"), ("EUR", "Euro")], max_value=1000, min_value=2)


class OptionalMoneyForm(forms.Form):
    money = MoneyField(required=False, currency_choices=[("SEK", "Swedish Krona")])


class MoneyModelForm(forms.ModelForm):
    class Meta:
        model = ModelWithVanillaMoneyField
        fields = ("money",)


class MoneyModelFormWithCallableDefault(forms.ModelForm):
    class Meta:
        model = ModelWithCallableDefault
        fields = ("money",)


class MoneyModelFormWithCallableDefaultCurrency(forms.ModelForm):
    class Meta:
        model = ModelWithCallableDefaultCurrency
        fields = ("money",)


class MoneyModelFormWithCallableCurrencyChoices(forms.ModelForm):
    class Meta:
        model = ModelWithCallableCurrencyChoices
        fields = ("money",)


class MoneyModelFormWithCallableDefaultAndCallableDefaultCurrency(forms.ModelForm):
    class Meta:
        model = ModelWithCallableDefaultAndDefaultCurrency
        fields = ("money",)


class QuoteForm(forms.Form):
    """Unbound quote form sharing the same dynamic paired defaults as the model."""

    price = MoneyField(default_amount=get_quote_price_default)
    cost = MoneyField(default_amount=get_quote_cost_default)


class QuoteModelForm(forms.ModelForm):
    class Meta:
        model = ModelWithPairedCallableDefaults
        fields = ("price", "cost")


class NullableModelForm(forms.ModelForm):
    class Meta:
        model = NullMoneyFieldModel
        fields = ("field",)


class DefaultMoneyModelForm(forms.ModelForm):
    class Meta:
        model = ModelWithDefaultAsString
        fields = ("money",)


class DefaultPrecisionModelForm(forms.ModelForm):
    class Meta:
        model = ModelWithDefaultPrecision
        fields = ("money",)


class MoneyModelFormWithValidation(forms.ModelForm):
    class Meta:
        model = ModelWithValidation
        fields = ("balance",)


class ValidatedMoneyModelForm(forms.ModelForm):
    class Meta:
        model = ValidatedMoneyModel
        fields = ("money",)


class PositiveValidatedMoneyModelForm(forms.ModelForm):
    class Meta:
        model = PositiveValidatedMoneyModel
        fields = ("money",)


class DisabledFieldForm(forms.ModelForm):
    money = MoneyField(disabled=True)

    class Meta:
        fields = "__all__"
        model = SimpleModel


class PreciseModelForm(forms.ModelForm):
    class Meta:
        fields = "__all__"
        model = PreciseModel


class PreciseForm(forms.Form):
    money = MoneyField()

    class Meta:
        fields = "__all__"
