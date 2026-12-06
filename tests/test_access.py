"""Aceite L1 do ticket 01 (parte 01a), criterio 4: modo de acesso declarado.

Contrato fixado (design-v0.1.md:108-113):
  - `ue_agent_qa.core.access.READ == "READ"` e `WRITE == "WRITE"`;
  - `TOOL_ACCESS`: dicionario `"<Classe>.<ferramenta>" -> READ | WRITE`;
  - `check_docstring(nome, docstring) -> str`: devolve o modo (`"READ"`/`"WRITE"`)
    quando a 1a linha da docstring termina, EXATAMENTE, no marcador
    `[access: <MODO>]` igual ao de `TOOL_ACCESS[nome]`; levanta `ValueError`
    quando nao termina, quando o marcador e de outro modo ou quando `nome` nao
    esta no manifesto. Docstring ausente (None): `ValueError` ou `TypeError`.

O manifesto e isolado com `mock.patch.dict(clear=True)` sobre o dado publico
`access.TOOL_ACCESS` (restaurado ao fim de cada teste); nenhum estado real.
Positivos e quase-acertos negativos em numero igual (A-260).
"""
import re
import unittest
from unittest import mock

from ue_agent_qa.core import access

READ_TOOL = "VisualToolset.compare_viewport"
WRITE_TOOL = "VisualToolset.save_baseline"
UNLISTED_TOOL = "VisualToolset.delete_everything"

# (ferramenta, docstring, modo esperado). Modo esperado e literal, independente das constantes.
ACCEPTED = [
    (READ_TOOL, "Compara o viewport com a referencia. [access: READ]", "READ"),
    (WRITE_TOOL, "Grava a referencia em baselines. [access: WRITE]", "WRITE"),
    (READ_TOOL, "[access: READ]", "READ"),
    (READ_TOOL, "Resumo. [access: READ]\n\n    Detalhe: o modo [access: WRITE] nao vale aqui.", "READ"),
    (READ_TOOL, "Compara [pixel] contra [ref]. [access: READ]", "READ"),
    (WRITE_TOOL, "Grava a referencia. [access: WRITE]\n", "WRITE"),
    (READ_TOOL, "Compara a visao do viewport (acao). [access: READ]", "READ"),
    (WRITE_TOOL, "Grava e substitui a referencia. [access: WRITE]\n\n    Altera o PNG versionado.", "WRITE"),
]

# Quase-acertos: cada um fica a um passo de ser aceito.
REJECTED = [
    (READ_TOOL, "Compara. [access: read]"),                  # caixa baixa
    (READ_TOOL, "Compara o viewport.\n[access: READ]"),      # marcador na 2a linha
    (READ_TOOL, "Compara. [access: READ] "),                 # espaco no fim
    (READ_TOOL, "Compara. [access:READ]"),                   # sem espaco apos os dois pontos
    (READ_TOOL, "Compara. [access: WRITE]"),                 # modo errado (manifesto diz READ)
    (WRITE_TOOL, "Grava. [access: READ]"),                   # modo errado no sentido oposto
    (READ_TOOL, "[access: READ] Compara o viewport."),       # marcador nao esta no fim
    (UNLISTED_TOOL, "Apaga tudo. [access: WRITE]"),          # marcador certo, mas fora do manifesto
]


class ManifestVocabularyTest(unittest.TestCase):
    def test_constantes_de_modo(self):
        self.assertEqual(access.READ, "READ")
        self.assertEqual(access.WRITE, "WRITE")

    def test_todo_valor_do_manifesto_e_read_ou_write(self):
        self.assertIsInstance(access.TOOL_ACCESS, dict)
        for name, mode in access.TOOL_ACCESS.items():
            with self.subTest(ferramenta=name):
                self.assertIn(mode, {access.READ, access.WRITE})

    def test_toda_chave_do_manifesto_e_classe_ponto_ferramenta(self):
        # fullmatch, nao `$`: nada de "Classe.ferramenta\n" passando.
        pattern = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*")
        for name in access.TOOL_ACCESS:
            with self.subTest(ferramenta=name):
                self.assertIsInstance(name, str)
                self.assertIsNotNone(pattern.fullmatch(name), "chave fora de <Classe>.<ferramenta>: %r" % name)


class CheckDocstringTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(
            access.TOOL_ACCESS, {READ_TOOL: "READ", WRITE_TOOL: "WRITE"}, clear=True
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_docstring_que_confere_devolve_o_modo(self):
        for name, docstring, expected in ACCEPTED:
            with self.subTest(ferramenta=name, docstring=docstring):
                self.assertEqual(access.check_docstring(name, docstring), expected)

    def test_quase_acerto_e_recusado_com_value_error(self):
        for name, docstring in REJECTED:
            with self.subTest(ferramenta=name, docstring=docstring):
                with self.assertRaises(ValueError):
                    access.check_docstring(name, docstring)

    def test_casos_aceitos_e_recusados_em_numero_igual(self):
        self.assertEqual(len(ACCEPTED), len(REJECTED))

    def test_docstring_vazia_e_recusada(self):
        with self.assertRaises(ValueError):
            access.check_docstring(READ_TOOL, "")

    def test_docstring_ausente_nunca_passa(self):
        with self.assertRaises((ValueError, TypeError)):
            access.check_docstring(READ_TOOL, None)


if __name__ == "__main__":
    unittest.main()
