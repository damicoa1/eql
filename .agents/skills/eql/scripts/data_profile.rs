// One big-endian f64 per cell, row-major. NaN represents a non-numeric cell.
use std::io::{self, Read};

#[derive(Clone, Default)]
struct Moments {
    n: u64,
    mean: f64,
    m2: f64,
    low: f64,
    high: f64,
}

impl Moments {
    fn add(&mut self, x: f64) {
        if self.n == 0 {
            self.low = x;
            self.high = x;
        }
        self.low = self.low.min(x);
        self.high = self.high.max(x);
        self.n += 1;
        let delta = x - self.mean;
        self.mean += delta / self.n as f64;
        self.m2 += delta * (x - self.mean);
    }
}

fn main() -> io::Result<()> {
    let width = std::env::args()
        .nth(1)
        .and_then(|s| s.parse::<usize>().ok())
        .unwrap_or(0);
    if !(1..=512).contains(&width) {
        std::process::exit(2);
    }
    let mut columns = vec![Moments::default(); width];
    let mut input = io::BufReader::new(io::stdin().lock());
    let mut row = vec![0; width * 8];
    loop {
        if input.read(&mut row[..1])? == 0 {
            break;
        }
        input.read_exact(&mut row[1..])?;
        for (column, bytes) in columns.iter_mut().zip(row.chunks_exact(8)) {
            let value = f64::from_be_bytes(bytes.try_into().unwrap());
            if value.is_finite() {
                column.add(value);
            }
        }
    }
    for c in columns {
        println!("{} {} {} {} {}", c.n, c.low, c.high, c.mean, c.m2);
    }
    Ok(())
}
