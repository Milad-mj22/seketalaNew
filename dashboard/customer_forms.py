from django import forms


class CustomerFilters(forms.Form):
    name_search = forms.CharField(label='\u062c\u0633\u062a\u200c\u0648\u062c\u0648\u06cc \u0646\u0627\u0645 \u0645\u0634\u062a\u0631\u06cc', max_length=200, required=False,
                                  widget=forms.TextInput(attrs={'type': 'search'}))
    channel = forms.ChoiceField(label='کانال فروش', required=False, choices=(
        ('', 'همه'), ('direct', 'غیر اسنپ‌فود'), ('snapp', 'اسنپ‌فود'),
    ))
    min_orders = forms.IntegerField(label='حداقل دفعات خرید', min_value=1, required=False)
    max_orders = forms.IntegerField(label='حداکثر دفعات خرید', min_value=1, required=False)
    min_amount = forms.IntegerField(label='حداقل مبلغ خالص (ریال)', min_value=0, required=False)
    max_amount = forms.IntegerField(label='حداکثر مبلغ خالص (ریال)', min_value=0, required=False)
    sort = forms.ChoiceField(label='ترتیب', required=False, choices=(
        ('', 'بیشترین دفعات خرید'), ('amount', 'بیشترین مبلغ خرید'),
        ('fewest', 'کمترین دفعات خرید'), ('lowest', 'کمترین مبلغ خرید'),
    ))

    def clean(self):
        data = super().clean()
        for measure in ('orders', 'amount'):
            low, high = data.get(f'min_{measure}'), data.get(f'max_{measure}')
            if low is not None and high is not None and low > high:
                self.add_error(f'max_{measure}', 'حداکثر نباید کمتر از حداقل باشد.')
        return data


class CampaignForm(forms.Form):
    name = forms.CharField(label='نام کمپین', max_length=255)
