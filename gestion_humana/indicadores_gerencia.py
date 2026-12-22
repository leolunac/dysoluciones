"""Solo agregados para el panel de Gerencia; no concede permisos de revisión/pago."""
from types import SimpleNamespace
from django import forms
from django.http import QueryDict
from django.utils import timezone
from .tablero_horas import preparar, resumen


class PeriodoGerencia(forms.Form):
    horas_desde=forms.DateField(label='Desde',widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    horas_hasta=forms.DateField(label='Hasta',widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))

    def clean(self):
        d=super().clean()
        if d.get('horas_desde') and d.get('horas_hasta') and d['horas_desde']>d['horas_hasta']:
            raise forms.ValidationError('La fecha inicial no puede ser posterior a la final.')
        return d


def contexto_gerencia(request):
    user=getattr(request,'user',None)
    if not user or not user.is_authenticated or not user.is_active:
        return {'visible':False}
    if not (user.is_superuser or user.groups.filter(name='GESTION_GERENCIA').exists()):
        return {'visible':False}
    hoy=timezone.localdate()
    datos={campo:request.GET.get(campo,valor) for campo,valor in {
        'horas_desde':hoy.replace(month=1,day=1).isoformat(),'horas_hasta':hoy.isoformat()}.items()}
    form=PeriodoGerencia(datos)
    contexto={'visible':True,'form_horas_gerencia':form,'puede_detalle_horas':user.has_perm('gestion_humana.revisar_horas_tecnicos')}
    if not form.is_valid():return contexto
    d=form.cleaned_data
    def consultar(base):
        q=QueryDict('',mutable=True);q.update(desde=d['horas_desde'].isoformat(),hasta=d['horas_hasta'].isoformat(),base_fecha=base)
        _,filas=preparar(SimpleNamespace(GET=q))
        return resumen(filas),q.urlencode()
    (atenciones,tecnicos,mensual,_),parametros=consultar('ATENCION')
    (pagos,tecnicos_pagados,_,mensual_pagado),parametros_pago=consultar('PAGO')
    contexto.update(horas_valido=True,atenciones=atenciones,pagos_periodo=pagos,
        mensual_horas=mensual,mensual_pagado=mensual_pagado,
        tecnicos_pagados=[t for t in tecnicos_pagados if t['pagado']],
        parametros_horas=parametros,parametros_pago=parametros_pago)
    return contexto
