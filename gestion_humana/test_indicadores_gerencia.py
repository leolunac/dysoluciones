from datetime import date
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group,Permission
from django.test import TestCase,RequestFactory
from django.template import Template,Context
from . import test_horas_tecnicos as fixtures
from .models import RevisionHorasTecnico
from .control_pagos_horas import registrar_accion
from .indicadores_gerencia import contexto_gerencia


class IndicadoresGerenciaTests(TestCase):
    setUp=fixtures.RevisionTests.setUp
    datos=fixtures.RevisionTests.datos

    def revision(self,**cambios):
        d=self.datos(salario_mensual='2100000',soporte_salario='Soporte de prueba reservado')
        d.update(cambios)
        self.assertEqual(self.client.post(self.url,d).status_code,302)
        return RevisionHorasTecnico.objects.order_by('-version').first()

    def gerente(self):
        u=get_user_model().objects.create_user(username='gerencia_prueba')
        u.groups.add(Group.objects.get_or_create(name='GESTION_GERENCIA')[0])
        return u

    def peticion(self,u,**filtros):
        req=RequestFactory().get('/gerencia/',filtros or {'horas_desde':'2026-12-01','horas_hasta':'2026-12-31'})
        req.user=u;return req

    def test_gerencia_sin_permisos_operativos_consulta_solo_agregados(self):
        self.revision();u=self.gerente()
        c=contexto_gerencia(self.peticion(u))
        self.assertTrue(c['visible']);self.assertFalse(c['puede_detalle_horas'])
        self.assertEqual(c['atenciones']['calculado'],Decimal('12500'))
        html=Template('{% load horas_gerencia %}{% indicadores_horas_gerencia request %}').render(Context({'request':self.peticion(u)}))
        self.assertIn('Horario extendido y emergencias: importes',html)
        self.assertNotIn('Soporte de prueba reservado',html)
        self.assertNotIn('Abrir matriz de atenciones',html)
        self.assertFalse(u.has_perm('gestion_humana.revisar_horas_tecnicos'))
        self.assertFalse(u.has_perm('gestion_humana.gestionar_pagos_horas'))

    def test_facturacion_no_ve_el_resumen_gerencial_ni_consulta_datos(self):
        with self.assertNumQueries(1):
            c=contexto_gerencia(self.peticion(self.usuario))
        self.assertEqual(c,{'visible':False})

    def test_versiones_anteriores_no_se_suman(self):
        self.revision();self.revision(version=1,hora_salida='18:30')
        c=contexto_gerencia(self.peticion(self.gerente()))
        self.assertEqual(c['atenciones']['informes'],1)
        self.assertEqual(c['atenciones']['calculado'],Decimal('25000'))

    def test_pagado_incluye_atencion_anterior_segun_fecha_real_pago(self):
        r=self.revision(fecha_entrada='2026-11-13',fecha_salida='2026-11-13')
        self.usuario.user_permissions.add(Permission.objects.get(codename='gestionar_pagos_horas'))
        registrar_accion(self.usuario,self.a.pk,r.pk,'APROBAR')
        registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=date(2026,12,22),referencia='Referencia de prueba')
        c=contexto_gerencia(self.peticion(self.gerente()))
        self.assertEqual(c['atenciones']['calculado'],0)
        self.assertEqual(c['pagos_periodo']['pagado'],Decimal('12500'))
        self.assertEqual(c['mensual_pagado'][0]['mes'],'2026-12')

    def test_periodo_invalido_no_consulta_importes(self):
        c=contexto_gerencia(self.peticion(self.gerente(),horas_desde='2026-12-31',horas_hasta='2026-12-01'))
        self.assertNotIn('atenciones',c)
        self.assertTrue(c['form_horas_gerencia'].errors)

    def test_inactivo_no_ve_indicadores(self):
        u=self.gerente();u.is_active=False
        self.assertEqual(contexto_gerencia(self.peticion(u)),{'visible':False})
