// Bounded postfix evaluator for greedy cap-set constructions. No external crates.
use std::io::{self, BufRead, Write};

const MAX: usize = 243;
const BOUND: i64 = 1_000_000_000;
type Column = [i64; MAX];

struct Grid {
    dimension: usize,
    size: usize,
    axes: [Column; 5],
    third: Vec<Vec<usize>>,
}

impl Grid {
    fn new(dimension: usize) -> Self {
        assert!((3..=5).contains(&dimension));
        let size = 3usize.pow(dimension as u32);
        let mut axes = [[0; MAX]; 5];
        for i in 0..size {
            let mut value = i;
            for axis in axes[..dimension].iter_mut().rev() {
                axis[i] = (value % 3) as i64;
                value /= 3;
            }
        }
        let mut third = vec![vec![0; size]; size];
        for (i, row) in third.iter_mut().enumerate() {
            for (j, index) in row.iter_mut().enumerate() {
                for axis in &axes[..dimension] {
                    *index = *index * 3 + ((6 - axis[i] - axis[j]) % 3) as usize;
                }
            }
        }
        Self {
            dimension,
            size,
            axes,
            third,
        }
    }

    fn score(&self, program: &str) -> Result<Vec<usize>, &'static str> {
        let mut stack = Vec::<Column>::with_capacity(16);
        for (pos, token) in program.split_whitespace().enumerate() {
            if pos >= 31 {
                return Err("invalid");
            }
            match token {
                "abs" | "mod3" => {
                    let a = stack.last_mut().ok_or("invalid")?;
                    for x in &mut a[..self.size] {
                        *x = if token == "abs" {
                            x.abs()
                        } else {
                            x.rem_euclid(3)
                        };
                    }
                }
                "+" | "-" | "*" => {
                    let b = stack.pop().ok_or("invalid")?;
                    let a = stack.last_mut().ok_or("invalid")?;
                    // Products of two bounded inputs fit in i64.
                    for i in 0..self.size {
                        a[i] = match token {
                            "+" => a[i] + b[i],
                            "-" => a[i] - b[i],
                            _ => a[i] * b[i],
                        };
                        if a[i].abs() > BOUND {
                            return Err("overflow");
                        }
                    }
                }
                _ => {
                    if let Some(axis) = ["x", "y", "z", "w", "v"][..self.dimension]
                        .iter()
                        .position(|&s| s == token)
                    {
                        stack.push(self.axes[axis]);
                    } else {
                        let value = token.parse::<i64>().map_err(|_| "invalid")?;
                        if !(-5..=5).contains(&value) || value.to_string() != token {
                            return Err("invalid");
                        }
                        stack.push([value; MAX]);
                    }
                }
            }
        }
        if stack.len() != 1 {
            return Err("invalid");
        }
        let scores = &stack[0];
        let mut order: Vec<_> = (0..self.size).collect();
        // Same ties as Python's stable descending sort.
        order.sort_unstable_by_key(|&i| (-scores[i], i));
        let mut blocked = [false; MAX];
        let mut chosen = Vec::<usize>::new();
        for i in order {
            if !blocked[i] {
                for &j in &chosen {
                    blocked[self.third[i][j]] = true;
                }
                chosen.push(i);
            }
        }
        chosen.sort_unstable();
        Ok(chosen)
    }
}

fn main() -> io::Result<()> {
    let dimension = std::env::args()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    let grid = Grid::new(dimension);
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        for program in line?.split('|') {
            match grid.score(program) {
                Ok(ids) => {
                    for id in ids {
                        write!(out, "{} ", id)?;
                    }
                }
                Err(error) => write!(out, "{}", error)?,
            }
            write!(out, "|")?;
        }
        writeln!(out)?;
        out.flush()?;
    }
    Ok(())
}
