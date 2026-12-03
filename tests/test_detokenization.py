"""Tests for `zeyrek.tokenization.detokenize`. The expected texts are what Zemberek
0.21.0's `TurkishDetokenizer.detokenize` and `detokenizeTokens` give for the same
tokens."""

import pytest

from zeyrek.tokenization import TokenType, detokenize, tokenize, tokenize_to_strings


@pytest.mark.parametrize(
    "text",
    [
        "Merhaba, nasılsın?",
        "Prof. Dr. Ahmet'e git! dedi Av. Mehmet.",
        "Saat, 10:20 ile 00:59 arasında.",
        "Elma, armut vb. meyveler; hepsi taze...",
        "Merhaba, Kaya Ivır ve Tunç Zıvır…",
        "Ah! Ne güzel? Değil mi:",
        "(Ali gel.)",
        "F-16'yı, (H1N1) H1N1'den.",
        "Bu {süslü} parantez ve [köşeli] parantez.",
        "Kitap (2020) 5. baskı.",
        "(2020)'de ve [TÜBİTAK]'ın projesi.",
        '"Ali\'ye", gel!...',
        'Hey "Ali" gel.',
        '"Soner boyle dedi"',
        '"Soner"\'e boyle dedi',
        '""',
        "«Çalıkuşu»'nu ve “Yaban”’ı okudum.",
        "Ona “merhaba” dedi; o da “selam”.",
        "‘foo'fo’",
        "x ‘y’ z",
        "'foo'",
        "Ali 'nin kitabı",
        "Ali \"Veli 'gel' dedi\" diye anlattı.",
        '("Merhaba")',
        "Fiyatı 100₺, 50€ veya $40 oldu.",
        "Hava 25°C civarında.",
        "Hava 25°C'de (yaklaşık %60 nem) ölçüldü.",
        "Sıcaklık 25°C.",
        "Açı 90° oldu.",
        "Hız sınırı 120 km/sa olarak belirlendi.",
        "Çok zeki (!) birisi, değil mi (?) acaba?",
        "Zemberek™ ve Google® ürünleri.",
        "a & b + c = d * e",
        "Bu-bir-deneme - ve -5 eksi.",
        "Harika olmuş 🥰, teşekkürler ❤️!",
        "#etiket @ali :) 3/4 oranında 12/05/2024'te.",
        "A.B.D.'de 2.000.000 kişi %50'si",
        "İnternet sitesi www.zemberek.com'da, e-posta ali@a.com.tr'ye.",
    ],
)
def test_detokenize_undoes_tokenize(text):
    assert detokenize(tokenize_to_strings(text)) == text
    assert detokenize(tokenize(text)) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Fiyat 20 £ ve 30 ¥ ve £ 5 oldu.", "Fiyat 20£ ve 30¥ ve £5 oldu."),
        ("100 °F. sıcaklık", "100°F. sıcaklık"),
        ('Ali " gel', 'Ali "gel'),
        ("a ’ b", "a’ b"),
        ("« ayraç »'da", "«ayraç»'da"),
    ],
)
def test_detokenize_respaces_text(text, expected):
    assert detokenize(tokenize(text)) == expected


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        ([], ""),
        (["", None, "Merhaba", "dünya", ".", ""], "Merhaba dünya."),
        (["%", "50", "indirim"], "%50 indirim"),
        (["%", "Ali"], "% Ali"),
        (["$", "40"], "$40"),
        (["40", "$"], "40$"),
        (["%50", "$"], "%50$"),
        (["%a", "$"], "%a $"),
        (["$", "Ali"], "$ Ali"),
        (["Ali", "$", "40"], "Ali $40"),
        (["₺", "5", "₺"], "₺5₺"),
        (["5", "₺", "€", "5"], "5₺ €5"),
        (["€", "\n", "5"], "€\n5"),
        (["25", "°", "C"], "25°C"),
        (["25", "°", "F."], "25°F."),
        (["25", "°", "F’ta"], "25°F’ta"),
        (["25", "°", "K"], "25° K"),
        (["°", "C"], "°C"),
        (["(", "2020", ")", "’", "de"], "(2020)’de"),
        (["(", "2020", ")", "'", "5"], "(2020) '5"),
        (["(", "2020", ")", "'"], "(2020) '"),
        (["(", "2020", ")", "'", "\n", "de"], "(2020) '\nde"),
        (["(", "a", ")", "'", "😀"], "(a) '😀"),
        (["}", "'", "a"], "}'a"),
        (['"', "Ali", '"', "'", "", "e"], '"Ali"\'e'),
        (["[", '"', "a", '"', "]", "'", "nın"], '["a"]\'nın'),
        (["“", "a", "”", "'", "İ"], "“a”'İ"),
        (["‘", "a", "’", "'", "ı"], "‘a’'ı"),
        (["Ali", "'", "ye"], "Ali 'ye"),
        (["Ali", "’", "ye"], "Ali’ ye"),
        (["Ali", "'nin"], "Ali 'nin"),
        (["‘", "a", "‘", "b"], "‘a ‘b"),
        (['"', "a", "'", "b", '"', "c", "'", "d"], "\"a 'b\" c' d"),
        (["(", "(", "a", ")", ")"], "((a))"),
        (["a", "/", "b"], "a/b"),
        (["/", "a"], "/a"),
        (["a", "…", "b"], "a… b"),
        (["x", "™"], "x™"),
        (["®", "x"], "® x"),
        (["x", "℠", "y"], "x℠ y"),
        (["x", "©", "y"], "x © y"),
        (["\n", "a"], "\na"),
        (["a", "\n", ",", "b"], "a\n, b"),
        (["a", "\r\n", "b"], "a\r\nb"),
        (["a", "\r", "(", "b", ")"], "a\r(b)"),
        (["a", " ", "b"], "a   b"),
    ],
)
def test_detokenize_strings(tokens, expected):
    assert detokenize(tokens) == expected


@pytest.mark.parametrize(
    "text", ["Hey  \nAli\tnaber\n", "iyi ❤️\ngüzel  👍", "  baş ve son  ", "a\r\nb"]
)
def test_detokenize_joins_tokens_with_spaces_as_they_are(text):
    assert detokenize(tokenize(text, keep_spaces=True)) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Merhaba,\nnasılsın?", "Merhaba,\nnasılsın?"),
        ("iyi❤️\ngüzel👍", "iyi ❤️\ngüzel 👍"),
        ('"Ali"\n\'e gel', '"Ali"\n\'e gel'),
        ("(2020)\n'de", "(2020)\n'de"),
        ("Ali\n,\nVeli", "Ali\n,\nVeli"),
        ("a\r\nb  c", "a\r\nb c"),
    ],
)
def test_detokenize_keeps_line_breaks(text, expected):
    tokens = [
        token
        for token in tokenize(text, keep_spaces=True)
        if token.type != TokenType.SpaceTab
    ]
    assert detokenize(tokens) == expected
