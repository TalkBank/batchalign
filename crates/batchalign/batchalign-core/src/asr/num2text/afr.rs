//! Afrikaans cardinal spellings follow [Unicode CLDR's Afrikaans rules](https://github.com/unicode-org/cldr/blob/main/common/rbnf/af.xml).
//! The ASR provider supplies no distinction between a year and a quantity.
const SMALL: [&str; 20] = [
    "nul",
    "een",
    "twee",
    "drie",
    "vier",
    "vyf",
    "ses",
    "sewe",
    "agt",
    "nege",
    "tien",
    "elf",
    "twaalf",
    "dertien",
    "veertien",
    "vyftien",
    "sestien",
    "sewentien",
    "agttien",
    "negentien",
];
const TENS: [&str; 8] = [
    "twintig", "dertig", "veertig", "vyftig", "sestig", "sewentig", "tagtig", "negentig",
];

pub(super) fn cardinal(digits: &str) -> Option<String> {
    // Read padded identifiers and values beyond CLDR's named scales digit by
    // digit. This preserves every digit, including significant initial zeros.
    if digits.len() > 18 || (digits.len() > 1 && digits.starts_with('0')) {
        let words: Option<Vec<_>> = digits
            .chars()
            .map(|c| c.to_digit(10).map(|i| SMALL[i as usize]))
            .collect();
        return Some(words?.join(" "));
    }
    digits.parse().ok().map(spell)
}

fn spell(n: u64) -> String {
    if n < 20 {
        return SMALL[n as usize].to_owned();
    }
    if n < 100 {
        let tens = TENS[(n / 10 - 2) as usize];
        return match n % 10 {
            0 => tens.to_owned(),
            unit => format!("{}-en-{tens}", SMALL[unit as usize]),
        };
    }

    let (scale, name) = match n {
        100..1_000 => (100, "honderd"),
        1_000..1_000_000 => (1_000, "duisend"),
        1_000_000..1_000_000_000 => (1_000_000, "miljoen"),
        1_000_000_000..1_000_000_000_000 => (1_000_000_000, "miljard"),
        1_000_000_000_000..1_000_000_000_000_000 => (1_000_000_000_000, "biljoen"),
        _ => (1_000_000_000_000_000, "biljard"),
    };
    let count = n / scale;
    let mut words = match (scale, count) {
        (100 | 1_000, 1) => name.to_owned(),
        (100, _) | (1_000, 2..=20) => format!("{}{name}", spell(count)),
        _ => format!("{} {name}", spell(count)),
    };
    let rest = n % scale;
    if rest != 0 {
        words.push(' ');
        words.push_str(&spell(rest));
    }
    words
}
