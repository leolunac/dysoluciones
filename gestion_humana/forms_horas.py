from datetime import date, datetime
from decimal import Decimal
from django import forms
from django.core.exceptions import ValidationError
from .clasificacion_horas import clasificar_horas
from .pagos_horas import calcular_pago_extendido


class RevisionHorasForm(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    fuente = forms.CharField(widget=forms.HiddenInput)
    tarifa_auxilio = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    fecha_entrada = forms.DateField(label='Fecha de entrada verificada', widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}))
    hora_entrada = forms.TimeField(label='Hora de entrada verificada', input_formats=['%H:%M'], widget=forms.TimeInput(format='%H:%M', attrs={'type': 'time'}))
    fecha_salida = forms.DateField(label='Fecha de salida verificada', widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}))
    hora_salida = forms.TimeField(label='Hora de salida verificada', input_formats=['%H:%M'], widget=forms.TimeInput(format='%H:%M', attrs={'type': 'time'}))
    contexto = forms.ChoiceField(label='Situación verificada', choices=[
        ('', 'Seleccione la situación'), ('NORMAL', 'Normal'), ('CONTINUA', 'Horario extendido'),
        ('LLAMADO', 'Emergencia')])
    festivos = forms.CharField(required=False, label='Fechas festivas verificadas dentro de esta atención',
        help_text='AAAA-MM-DD, separadas por coma. No se presume el calendario de festivos.',
        widget=forms.TextInput(attrs={'placeholder': 'Ejemplo: 2026-12-25'}))
    salario_mensual = forms.DecimalField(required=False, label='Sueldo mensual verificado para horario extendido',
        min_value=Decimal('0.01'), max_digits=14, decimal_places=2,
        widget=forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}),
        help_text='En pesos, sin separadores de miles. Verifique el sueldo aplicable a la fecha de la atención. Sin sueldo, el pago queda pendiente; no se presume cero.')
    soporte_salario = forms.CharField(required=False, max_length=1000, label='Referencia del sueldo utilizado',
        help_text='Contrato, nómina u otro soporte verificado para esta fecha.', widget=forms.TextInput)
    motivo = forms.CharField(label='Motivo de la revisión o corrección', max_length=2000, widget=forms.Textarea(attrs={'rows': 2}))
    verificacion = forms.CharField(label='Verificación con portería / soporte consultado', max_length=2000, widget=forms.Textarea(attrs={'rows': 2}))
    confirmado = forms.BooleanField(label='Verifiqué los horarios, las fechas festivas y, cuando aplica, el sueldo utilizado. Autorizo registrar esta revisión.')

    def __init__(self,*args,**kwargs):
        self.tarifa=kwargs.pop('tarifa',None)
        super().__init__(*args,**kwargs)

    def clean(self):
        datos = super().clean()
        version=self.tarifa.pk if self.tarifa else 0
        if datos.get('tarifa_auxilio') is not None and datos['tarifa_auxilio']!=version:
            raise ValidationError('Gerencia cambió el auxilio. Recargue y revise los parámetros antes de guardar.')
        campos = ('fecha_entrada', 'hora_entrada', 'fecha_salida', 'hora_salida', 'contexto')
        if all(datos.get(c) for c in campos):
            entrada = datetime.combine(datos['fecha_entrada'], datos['hora_entrada'])
            salida = datetime.combine(datos['fecha_salida'], datos['hora_salida'])
            try:
                festivos = [date.fromisoformat(s.strip()) for s in datos.get('festivos', '').split(',') if s.strip()]
                if any(d < entrada.date() or d > salida.date() for d in festivos):
                    raise ValueError('Las fechas festivas deben pertenecer a la atención verificada.')
                self.resultado = clasificar_horas(entrada, salida, datos['contexto'], festivos)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            datos.update(entrada_local=entrada, salida_local=salida)
            self.resultado['parametros_auxilio'] = (
                {'estado':'CONFIGURADO','version':self.tarifa.pk,'valor':str(self.tarifa.valor),
                 'autorizado_por':self.tarifa.creado_por.get_username(),'fecha':self.tarifa.creado.isoformat()}
                if self.tarifa else {'estado':'PENDIENTE_CONFIGURACION'})
            if not any(campo in self.errors for campo in ('salario_mensual', 'soporte_salario')):
                try:
                    self.resultado['pago_extendido'] = calcular_pago_extendido(
                        self.resultado['minutos']['EXTENDIDO'], datos.get('salario_mensual'), datos.get('soporte_salario', ''))
                except ValueError as exc:
                    self.add_error('soporte_salario', str(exc))
        return datos
