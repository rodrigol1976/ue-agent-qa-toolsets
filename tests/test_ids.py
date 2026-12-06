"""Aceite L1 do ticket 01 (parte 01a), criterio 5: nada do chamador vira caminho.

Contrato fixado (design-v0.1.md:118-120, regra 9):
  - `validate_name(v)`    aceita `^[a-z0-9][a-z0-9_-]{0,63}$`;
  - `validate_run_id(v)`  aceita `^[0-9]{8}T[0-9]{6}Z(-[a-z0-9_-]{1,32})?$`;
  - `validate_label(v)`   aceita ate 32 caracteres, o mesmo limite e o mesmo
    alfabeto (`[a-z0-9_-]`) do sufixo do run_id [NV: alfabeto do label inferido
    do sufixo, design-v0.1.md:119 e :471];
  - valido: devolve o proprio valor, sem alterar; invalido: `ValueError`;
  - tipo errado (None, 1, bytes, lista): `ValueError` OU `TypeError` (escolha
    deste teste: aceitar os dois; o que nao pode e devolver sucesso, por
    exemplo coagindo `1` para `"1"`).

A regra e de TEXTO INTEIRO: `demo_front\\n` (quebra de linha no fim) e recusado;
em Python `$` casa antes do `\\n` final, entao o teste precisa dele.
Positivos e negativos perto da borda em numero igual por validador (A-260).
"""
import unittest

from ue_agent_qa.core import ids

STAMP = "20261206T150000Z"

NAME_OK = [
    "demo_front", "a", "a" * 64, "0abc", "9", "a-b_c", "demo-front-2", "baseline_01",
]
NAME_BAD = [
    "demo_front\n", "Demo_front", "-demo", "demo front", "../demo", "a" * 65, "démo", "",
]

RUN_ID_OK = [
    STAMP,
    STAMP + "-fixtures-pass",
    STAMP + "-a",
    STAMP + "-" + "a" * 32,
    STAMP + "-a_b-c",
    "00000000T000000Z",
    "99991231T235959Z",
    STAMP + "-0",
    STAMP + "-run_2-b",
]
RUN_ID_BAD = [
    "20261206T150000",            # sem o Z
    STAMP + "\n",                 # quebra de linha final
    STAMP + "-",                  # separador sem sufixo
    STAMP + "-" + "a" * 33,       # sufixo de 33
    "20261206T150000z",           # z minusculo
    STAMP + "-A",                 # sufixo em maiuscula
    "",
    "٢٠٢٦١٢٠٦T150000Z",  # digitos arabe-indicos
    "../" + STAMP,                # caminho
]

LABEL_OK = [
    "a" * 32, "a", "fixtures-pass", "pass_1", "0", "ab-cd_ef", "x9", "a1-b2_c3",
]
LABEL_BAD = [
    "a" * 33, "fix pass", "Fixtures", "a\n", "../x", "ação", "a/b", "a.b",
]

WRONG_TYPES = [None, 1, b"demo", ["demo"]]


class _ValidatorCases:
    """Mixin (nao e TestCase: so as tres classes abaixo sao coletadas, nunca uma base vazia)."""

    validator = None
    ok = ()
    bad = ()

    def test_valido_devolve_o_proprio_valor(self):
        for value in self.ok:
            with self.subTest(valor=value):
                self.assertEqual(type(self).validator(value), value)

    def test_invalido_levanta_value_error(self):
        for value in self.bad:
            with self.subTest(valor=value):
                with self.assertRaises(ValueError):
                    type(self).validator(value)

    def test_tipo_errado_levanta_e_nunca_devolve_sucesso(self):
        for value in WRONG_TYPES:
            with self.subTest(valor=value):
                with self.assertRaises((ValueError, TypeError)):
                    type(self).validator(value)

    def test_positivos_e_negativos_em_numero_igual(self):
        self.assertEqual(len(self.ok), len(self.bad))


class ValidateNameTest(_ValidatorCases, unittest.TestCase):
    validator = staticmethod(ids.validate_name)
    ok = NAME_OK
    bad = NAME_BAD


class ValidateRunIdTest(_ValidatorCases, unittest.TestCase):
    validator = staticmethod(ids.validate_run_id)
    ok = RUN_ID_OK
    bad = RUN_ID_BAD


class ValidateLabelTest(_ValidatorCases, unittest.TestCase):
    validator = staticmethod(ids.validate_label)
    ok = LABEL_OK
    bad = LABEL_BAD


if __name__ == "__main__":
    unittest.main()
