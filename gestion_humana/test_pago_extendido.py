from datetime import date
from decimal import Decimal
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from .models import RevisionHorasTecnico, Empleado, ContratoLaboral
from .pagos_horas import calcular_pago_extendido
from .test_horas_tecnicos import RevisionTests


class FormulaExtendidoTests(SimpleTestCase):
    def test_una_hora_con_divisor_210_y_factor_125(self):
        r=calcular_pago_extendido(60,Decimal('2100000'),'Sueldo de prueba')
        self.assertEqual(r['total'],'12500.00')
        self.assertEqual(r['divisor'],'210')
        self.assertEqual(r['factor'],'1.25')

    def test_minutos_fraccionarios_y_redondeo_final(self):
        r=calcular_pago_extendido(90,Decimal('2133530'),'Referencia de prueba')
        self.assertEqual(r['horas'],'1.5')
        self.assertEqual(r['total'],'19049.38')
        self.assertEqual(calcular_pago_extendido(60,Decimal('2133530'),'Referencia')['total'],'12699.58')

    def test_sin_salario_es_pendiente_no_cero(self):
        r=calcular_pago_extendido(60)
        self.assertEqual(r['estado'],'PENDIENTE_SALARIO')
        self.assertNotIn('total',r)

    def test_sin_extendido_no_calcula_normal_o_emergencia(self):
        r=calcular_pago_extendido(0,Decimal('2100000'),'Referencia')
        self.assertEqual(r['estado'],'NO_APLICA')
        self.assertNotIn('total',r)

    def test_salario_cero_negativo_o_no_finito_no_se_calcula(self):
        for s in ('0','-1','NaN','Infinity'):
            with self.assertRaises(ValueError): calcular_pago_extendido(60,s,'Referencia')

    def test_soporte_requerido_si_hay_calculo(self):
        with self.assertRaises(ValueError): calcular_pago_extendido(60,2100000,' ')

    def test_minutos_invalidos(self):
        for m in (-1,1.5,True):
            with self.assertRaises(ValueError): calcular_pago_extendido(m,2100000,'Referencia')


class PagoExtendidoVistaTests(TestCase):
    setUp = RevisionTests.setUp
    datos = RevisionTests.datos

    def datos_pago(self,**cambios):
        d=self.datos(hora_entrada='16:00',hora_salida='18:00',salario_mensual='2100000.00',soporte_salario='Sueldo verificado, prueba local')
        d.update(cambios)
        return d

    def test_solo_paga_franja_extendida_y_conserva_reporte(self):
        self.assertEqual(self.client.post(self.url,self.datos_pago()).status_code,302)
        r=RevisionHorasTecnico.objects.get()
        self.assertEqual(r.clasificacion['minutos']['NORMAL'],30)
        self.assertEqual(r.clasificacion['pago_extendido']['total'],'18750.00')
        self.a.refresh_from_db()
        self.assertEqual(self.a.hora_salida.hour,19)
        self.assertContains(self.client.get(self.url),'18750.00')

    def test_preview_no_guarda_y_no_confia_en_total_enviado(self):
        respuesta=self.client.post(self.url,self.datos_pago(accion='calcular',total='999999'))
        self.assertContains(respuesta,'18750.00')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_sueldo_sin_soporte_impide_guardar(self):
        self.assertContains(self.client.post(self.url,self.datos_pago(soporte_salario='')),'soporte del sueldo')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_sin_salario_se_guarda_verificacion_pendiente_de_importe(self):
        self.client.post(self.url,self.datos_pago(salario_mensual='',soporte_salario=''))
        self.assertEqual(RevisionHorasTecnico.objects.get().clasificacion['pago_extendido']['estado'],'PENDIENTE_SALARIO')

    def test_emergencia_no_utiliza_formula_de_extendido(self):
        self.client.post(self.url,self.datos_pago(contexto='LLAMADO'))
        r=RevisionHorasTecnico.objects.get()
        self.assertEqual(r.clasificacion['pago_extendido']['estado'],'NO_APLICA')
        self.assertNotIn('total',r.clasificacion['pago_extendido'])
        self.assertEqual(r.clasificacion['minutos_emergencia_reconocidos'],120)

    def test_nueva_revision_no_recalcula_historial(self):
        self.client.post(self.url,self.datos_pago())
        self.client.post(self.url,self.datos_pago(version=1,salario_mensual='4200000'))
        anteriores=list(RevisionHorasTecnico.objects.all())
        self.assertEqual(anteriores[0].clasificacion['pago_extendido']['total'],'37500.00')
        self.assertEqual(anteriores[1].clasificacion['pago_extendido']['total'],'18750.00')
        self.assertEqual(self.client.get(self.url).context['form']['salario_mensual'].value(),'4200000')

    def contrato(self):
        e=Empleado.objects.create(tecnico=self.tecnico,tipo_empleado='TECNICO',numero_documento='PRUEBA-HORAS',
            nombres='Técnico',apellidos='Prueba',cargo='Técnico',fecha_ingreso=date(2026,1,1),
            creado_por=self.usuario,actualizado_por=self.usuario)
        return ContratoLaboral.objects.create(empleado=e,tipo='INDEFINIDO',fecha_inicio=date(2026,1,1),cargo='Técnico',salario=Decimal('2100000'),creado_por=self.usuario)

    def test_sugiere_contrato_que_cubre_fecha(self):
        c=self.contrato()
        form=self.client.get(self.url).context['form']
        self.assertEqual(form['salario_mensual'].value(),Decimal('2100000'))
        self.assertIn(str(c.pk),form['soporte_salario'].value())

    def test_no_sugiere_salario_actual_para_fecha_sin_contrato_vigente(self):
        c=self.contrato();c.fecha_inicio=date(2027,1,1);c.save()
        self.assertIsNone(self.client.get(self.url).context['form']['salario_mensual'].value())

    def test_historico_no_adquiere_pago_al_consultarlo(self):
        self.client.post(self.url,self.datos())
        r=RevisionHorasTecnico.objects.get()
        anterior=r.clasificacion.copy();anterior.pop('pago_extendido')
        # Simula una revisión creada antes del cálculo; la aplicación no la edita.
        RevisionHorasTecnico.objects.filter(pk=r.pk).update(clasificacion=anterior)
        self.contrato()
        self.assertContains(self.client.get(self.url),'Revisión histórica sin cálculo monetario')
        r.refresh_from_db();self.assertNotIn('pago_extendido',r.clasificacion)

    def test_permiso_sigue_siendo_obligatorio_para_ver_sueldo(self):
        self.contrato();self.usuario.user_permissions.clear()
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.assertEqual(self.client.post(self.url,self.datos_pago()).status_code,403)
