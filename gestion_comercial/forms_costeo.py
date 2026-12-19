from datetime import date, time
from decimal import Decimal
from django import forms
from django.utils import timezone
from .calculos_costeo import TARIFAS, reglas_iniciales
from .modelos_costeo import ConfiguracionCosteo, CosteoServicio
from .materiales_facturacion import _cotizaciones_aprobadas


class PublicarConfiguracionForm(forms.Form):
    nombre = forms.CharField(max_length=100, label='Nombre de la vigencia')
    vigente_desde = forms.DateField(label='Aplicar a servicios desde', widget=forms.DateInput(attrs={'type':'date'}, format='%Y-%m-%d'))
    administracion = forms.DecimalField(label='Administración predeterminada (%)', min_value=0, max_value=999, decimal_places=2)
    utilidad = forms.DecimalField(label='Utilidad sobre la base de cobro (%)', min_value=0, max_value=999, decimal_places=2)
    iva = forms.DecimalField(label='IVA (%)', min_value=0, max_value=100, decimal_places=2)
    bloque_minutos = forms.ChoiceField(label='Aproximar el tiempo hacia arriba a bloques de', choices=[('15','15 minutos'),('30','30 minutos'),('60','1 hora')])
    redondeo = forms.ChoiceField(label='Cuando el técnico trabaja en varias franjas', choices=[
        ('PROPORCIONAL','Redondear el total del técnico y distribuir proporcionalmente'),
        ('ULTIMA','Redondear el total y asignar la diferencia a la última franja'),
        ('POR_FRANJA','Redondear cada franja por separado (puede aumentar las horas)')])
    inicio_dia = forms.TimeField(label='Inicio de tarifa diurna sábado / domingo', widget=forms.TimeInput(attrs={'type':'time'}))
    inicio_noche = forms.TimeField(label='Inicio de tarifa nocturna sábado / domingo', widget=forms.TimeInput(attrs={'type':'time'}))
    corte_aux_semana = forms.TimeField(label='Auxilio entre semana: hora de corte', widget=forms.TimeInput(attrs={'type':'time'}))
    corte_aux_sabado = forms.TimeField(label='Auxilio sábado: hora de corte', widget=forms.TimeInput(attrs={'type':'time'}))
    festivos = forms.CharField(required=False, label='Festivos de esta vigencia (una fecha AAAA-MM-DD por línea)', widget=forms.Textarea(attrs={'rows':4}))
    confirmar = forms.BooleanField(label='Revisé las tarifas, horarios, festivos y la distribución del redondeo. Publicar esta nueva vigencia.')

    def __init__(self, *args, reglas=None, **kwargs):
        r = reglas or reglas_iniciales()
        inicial = {k:r[k] for k in ('administracion','utilidad','iva','bloque_minutos','redondeo','inicio_dia','inicio_noche','corte_aux_semana','corte_aux_sabado')}
        inicial['festivos'] = '\n'.join(r['festivos'])
        inicial.update(nombre='Tarifas y horarios', vigente_desde=timezone.localdate())
        kwargs.setdefault('initial', inicial)
        super().__init__(*args, **kwargs)
        for d, label in enumerate(('lunes','martes','miércoles','jueves','viernes')):
            horario = r['horarios'].get(str(d))
            self.fields[f'dia_{d}'] = forms.BooleanField(required=False, label=f'Jornada normal el {label}', initial=bool(horario))
            for pos, nombre in enumerate(('entrada','salida')):
                self.fields[f'{nombre}_{d}'] = forms.TimeField(required=False, label=f'{label.capitalize()}: {nombre}', initial=horario[pos] if horario else None, widget=forms.TimeInput(attrs={'type':'time'}))
        for clave, (label, _) in TARIFAS.items():
            self.fields[f'tarifa_{clave}'] = forms.DecimalField(label=label, min_value=0, max_value=Decimal('99999999999.99'), decimal_places=2, initial=r['tarifas'][clave])

    def clean(self):
        d = super().clean()
        if d.get('inicio_dia') and d.get('inicio_noche') and d['inicio_dia'] >= d['inicio_noche']:
            self.add_error('inicio_noche', 'Debe ser posterior al inicio de la franja diurna.')
        for n in range(5):
            if d.get(f'dia_{n}'):
                a,b = d.get(f'entrada_{n}'), d.get(f'salida_{n}')
                if not a or not b or a >= b:
                    self.add_error(f'salida_{n}', 'Defina una entrada y una salida posterior dentro del mismo día.')
        fechas=[]
        for linea in d.get('festivos','').splitlines():
            if not linea.strip(): continue
            try: fechas.append(date.fromisoformat(linea.strip()).isoformat())
            except ValueError: self.add_error('festivos', f'Fecha inválida: {linea[:50]}')
        d['fechas_festivas'] = sorted(set(fechas))
        if d.get('vigente_desde') and ConfiguracionCosteo.objects.filter(vigente_desde=d['vigente_desde']).exists():
            self.add_error('vigente_desde','Ya existe una configuración con esta fecha. Las vigencias publicadas se conservan; cree una nueva fecha de vigencia.')
        return d

    def reglas(self):
        d=self.cleaned_data
        return dict(tarifas={k:str(d[f'tarifa_{k}']) for k in TARIFAS},
            horarios={str(n):[d[f'entrada_{n}'].strftime('%H:%M'),d[f'salida_{n}'].strftime('%H:%M')] for n in range(5) if d[f'dia_{n}']},
            inicio_dia=d['inicio_dia'].strftime('%H:%M'), inicio_noche=d['inicio_noche'].strftime('%H:%M'),
            corte_aux_semana=d['corte_aux_semana'].strftime('%H:%M'), corte_aux_sabado=d['corte_aux_sabado'].strftime('%H:%M'),
            bloque_minutos=int(d['bloque_minutos']), redondeo=d['redondeo'], festivos=d['fechas_festivas'],
            administracion=str(d['administracion']), utilidad=str(d['utilidad']), iva=str(d['iva']))


class CrearCosteoForm(forms.Form):
    configuracion = forms.ModelChoiceField(queryset=ConfiguracionCosteo.objects.none(), label='Tarifas y horarios publicados')
    def __init__(self, *args, informe, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['configuracion'].queryset = ConfiguracionCosteo.objects.filter(vigente_desde__lte=informe.fecha)
        self.fields['configuracion'].initial = self.fields['configuracion'].queryset.first()


class AjustesCosteoForm(forms.Form):
    version = forms.IntegerField(widget=forms.HiddenInput)
    administracion = forms.DecimalField(min_value=0, max_value=999, decimal_places=2, label='Administración (%)')
    utilidad = forms.DecimalField(min_value=0, max_value=999, decimal_places=2, label='Utilidad sobre la base de cobro (%)')
    iva = forms.DecimalField(min_value=0, max_value=100, decimal_places=2, label='IVA (%)')
    modalidad = forms.ChoiceField(choices=CosteoServicio._meta.get_field('modalidad').choices, label='Forma de calcular el cobro')
    cotizacion = forms.ModelChoiceField(queryset=_cotizaciones_aprobadas().none(), required=False, label='Cotización aprobada internamente de esta unidad')
    alcance_revisado = forms.BooleanField(required=False, label='Verifiqué cotización, contrato y alcance. Los conceptos cobrables corresponden a lo que se facturará.')
    observaciones_alcance = forms.CharField(required=False, label='Alcance del cobro / justificación de conceptos adicionales', widget=forms.Textarea(attrs={'rows':3}))

    def __init__(self, *args, costeo, **kwargs):
        kwargs.setdefault('initial', {k:getattr(costeo,k) for k in ('version','administracion','utilidad','iva','modalidad','cotizacion','alcance_revisado','observaciones_alcance')})
        super().__init__(*args, **kwargs)
        self.fields['cotizacion'].queryset = _cotizaciones_aprobadas().filter(cliente_id=costeo.liquidacion.cliente_id)


class LineaCosteoForm(forms.Form):
    linea_id = forms.IntegerField(widget=forms.HiddenInput)
    cantidad = forms.DecimalField(min_value=0, max_value=Decimal('99999999.99'), decimal_places=2, label='Cantidad / horas a liquidar')
    costo_sugerido = forms.DecimalField(required=False, disabled=True, decimal_places=2, label='Costo neto sugerido (referencia)')
    base_sugerida = forms.DecimalField(required=False, disabled=True, decimal_places=2, label='Base sugerida antes del descuento')
    costo_unitario = forms.DecimalField(min_value=0, max_value=Decimal('99999999999.99'), decimal_places=2, label='Costo real unitario para la empresa')
    base_cobro_unitario = forms.DecimalField(min_value=0, max_value=Decimal('99999999999.99'), decimal_places=2, label='Base de cobro unitaria antes de porcentajes e IVA')
    costo_confirmado = forms.BooleanField(required=False, label='Costo real confirmado')
    cobrable = forms.BooleanField(required=False, label='Cobrar por separado')
    observaciones = forms.CharField(required=False, label='Motivo / soporte del ajuste', widget=forms.TextInput)

    def __init__(self, *args, linea, **kwargs):
        self.linea = linea
        inicial = dict(linea_id=linea.pk, cantidad=linea.cantidad, costo_unitario=linea.costo_unitario,
            base_cobro_unitario=linea.base_unitaria_efectiva, costo_confirmado=linea.costo_confirmado,
            cobrable=linea.cobrable, observaciones=linea.observaciones,
            costo_sugerido=linea.origen.get('costo_sugerido'),
            base_sugerida=linea.origen.get('base_sugerida'))
        # Las sugerencias actuales no alteran los valores guardados de la liquidacion.
        if linea.origen.get('tipo') == 'material':
            from operacion.models import AccesorioActividad
            consumo = AccesorioActividad.objects.select_related('accesorio__producto_inventario').filter(pk=linea.origen.get('consumo')).first()
            producto = getattr(consumo.accesorio, 'producto_inventario', None) if consumo and consumo.accesorio_id else None
            if producto:
                inicial['costo_sugerido'] = producto.costo_neto_ultimo
                inicial['base_sugerida'] = producto.precio_referencia
        kwargs.setdefault('initial', inicial)
        super().__init__(*args, **kwargs)
        if linea.origen.get('tipo') == 'material':
            self.fields['cantidad'].disabled = True
            self.fields['cobrable'].disabled = True

    def clean(self):
        datos = super().clean()
        if datos.get('linea_id') != self.linea.pk:
            self.add_error('linea_id', 'El renglon no corresponde a esta linea de la liquidacion.')
        cambio = (
            datos.get('costo_unitario') is not None and datos['costo_unitario'] != self.linea.costo_unitario
        ) or (
            datos.get('base_cobro_unitario') is not None and datos['base_cobro_unitario'] != self.linea.base_unitaria_efectiva
        )
        if cambio and not (datos.get('observaciones') or '').strip():
            self.add_error('observaciones', 'Explique el ajuste del costo real o de la base de cobro.')
        return datos


class AgregarConceptoForm(forms.Form):
    version = forms.IntegerField(widget=forms.HiddenInput)
    tipo = forms.ChoiceField(choices=[('MANO_OBRA','Mano de obra'),('HORA_ADICIONAL','Horas adicionales'),('TRANSPORTE','Transporte'),('AUXILIO','Auxilio'),('OTRO','Otro costo')])
    tarifa = forms.ChoiceField(required=False, label='Tarifa de la vigencia (opcional)', choices=[('','Valor manual')]+[(k,v[0]) for k,v in TARIFAS.items() if k in ('bomba','tablero','vehiculo','carro','moto','fuera') or k.startswith('aux_')])
    descripcion = forms.CharField(max_length=250, label='Concepto y responsable cuando corresponda')
    cantidad = forms.DecimalField(min_value=Decimal('.01'), max_value=Decimal('99999999.99'), decimal_places=2, initial=1)
    costo_unitario = forms.DecimalField(min_value=0, max_value=Decimal('99999999999.99'), decimal_places=2, initial=0, label='Costo unitario (solo si eligió valor manual)')
    base_cobro_unitario = forms.DecimalField(required=False, min_value=0, max_value=Decimal('99999999999.99'), decimal_places=2, label='Base de cobro unitaria (vacio: igual al costo)')
    cobrable = forms.BooleanField(required=False, initial=True, label='Cobrar por separado')
    observaciones = forms.CharField(required=True, label='Justificación / soporte', widget=forms.Textarea(attrs={'rows':2}))
