from datetime import date
from copy import deepcopy
from django.test import SimpleTestCase,TestCase
from django.urls import reverse
from .festivos_colombia import festivos_colombia,festivos_periodo,VERSION_CALENDARIO
from . import test_liquidacion_sencilla as fixtures
from .parametros_liquidacion import ParametrosLiquidacion,guardar_parametros
from .models import RevisionHorasTecnico


class CalendarioColombiaTests(SimpleTestCase):
    def test_festivos_diciembre_y_reyes_enero_automaticos(self):
        self.assertEqual(sorted(d.isoformat() for d in festivos_colombia(2026) if d.month==12),['2026-12-08','2026-12-25'])
        f=festivos_colombia(2027)
        self.assertIn(date(2027,1,1),f);self.assertIn(date(2027,1,11),f)
        self.assertNotIn(date(2027,1,6),f)

    def test_semana_santa_y_festivos_moviles_2026(self):
        f=festivos_colombia(2026)
        for d in ('2026-04-02','2026-04-03','2026-05-18','2026-06-08','2026-06-15'):
            self.assertIn(date.fromisoformat(d),f)
        self.assertNotIn(date(2026,5,14),f)

    def test_no_confunde_velitas_nochebuena_ni_domingo_con_festivo_nacional(self):
        f=festivos_colombia(2026)
        for d in ('2026-12-07','2026-12-24','2026-12-27'):
            self.assertNotIn(date.fromisoformat(d),f)

    def test_reglas_de_lunes_y_festivos_fijos_en_varios_anios(self):
        for anio in range(2024,2036):
            f=festivos_colombia(anio)
            for mes,dia in ((1,6),(3,19),(6,29),(8,15),(10,12),(11,1),(11,11)):
                inicio=date(anio,mes,dia)
                tras=[d for d in f if d>=inicio and (d-inicio).days<7 and d.weekday()==0]
                self.assertEqual(len(tras),1)
            self.assertIn(date(anio,12,25),f)
        with self.assertRaises(ValueError):festivos_colombia(True)
        with self.assertRaises(ValueError):festivos_colombia(1500)

    def test_nuevo_festivo_de_julio_desde_2026_sin_retroactividad(self):
        self.assertIn(date(2026,7,13),festivos_colombia(2026))
        self.assertNotIn(date(2026,7,9),festivos_colombia(2026))
        self.assertIn(date(2027,7,12),festivos_colombia(2027))
        self.assertNotIn(date(2025,7,14),festivos_colombia(2025))

    def test_periodo_cruza_anio_sin_cargar_otro_calendario(self):
        f=festivos_periodo(date(2026,12,31),date(2027,1,1))
        self.assertIn('2027-01-01',f)
        self.assertIn('2026-12-25',f)
        self.assertIn('2027-01-11',f)


class FestivosAutomaticosFlujoTests(TestCase):
    setUp=fixtures.FlujoSimpleTests.setUp
    datos=fixtures.FlujoSimpleTests.datos
    revisar=fixtures.FlujoSimpleTests.revisar

    def test_navidad_sin_fecha_manual_usa_14000_y_guarda_calendario(self):
        self.assertEqual(self.param.reglas['festivos'],[])
        r=self.revisar(fecha_entrada='2026-12-25',fecha_salida='2026-12-25')
        self.assertEqual(r.clasificacion['pago_emergencia']['total'],'28000.00')
        self.assertEqual(r.clasificacion['festivos_verificados'],['2026-12-25'])
        self.assertEqual(r.clasificacion['calendario_festivos']['version'],VERSION_CALENDARIO)

    def test_cambio_de_anio_y_reyes_trasladado_sin_parametros_nuevos(self):
        for dia in ('2027-01-01','2027-01-11'):
            d=self.datos(fecha_entrada=dia,fecha_salida=dia)
            p=self.client.post(self.nueva,d)
            self.assertEqual(p.context['resultado']['pago_emergencia']['total'],'28000.00')
        d=self.datos(fecha_entrada='2027-01-06',fecha_salida='2027-01-06')
        p=self.client.post(self.nueva,d)
        self.assertEqual(p.context['resultado']['pago_emergencia']['total'],'20000.00')

    def test_festivo_no_se_acepta_como_jornada_normal(self):
        d=self.datos(fecha_entrada='2026-12-08',fecha_salida='2026-12-08',hora_entrada='08:00',hora_salida='09:00',contexto='NORMAL')
        p=self.client.post(self.nueva,d)
        self.assertContains(p,'fuera de la jornada normal')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_extendido_festivo_no_inventa_factor(self):
        d=self.datos(fecha_entrada='2026-12-25',fecha_salida='2026-12-25',hora_entrada='08:00',hora_salida='09:00',contexto='CONTINUA')
        p=self.client.post(self.nueva,d)
        self.assertEqual(p.context['resultado']['pago_liquidacion']['estado'],'PENDIENTE_FACTOR')

    def test_configuracion_sin_campo_manual_y_no_exige_nueva_version(self):
        self.client.force_login(self.gerente)
        p=self.client.get(reverse('gestion_humana:parametros_liquidacion'))
        self.assertNotIn('festivos',p.context['form'].fields)
        self.assertContains(p,'Festivos de Colombia: automáticos')
        self.assertEqual(ParametrosLiquidacion.objects.count(),1)

    def test_no_altera_snapshot_guardado(self):
        r=self.revisar();anterior=deepcopy(r.clasificacion)
        guardar_parametros(self.gerente,date(2027,1,1),dict(self.r,hora_especial='15000'),'Nuevo año',self.param.pk)
        self.client.get(self.nueva)
        r.refresh_from_db()
        self.assertEqual(r.clasificacion,anterior)
