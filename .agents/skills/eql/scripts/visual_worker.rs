// Visual-only wrapper. Keep the pinned physics worker and its numerical method intact.
#[allow(dead_code)]
mod simulator {
    include!("physics.rs");

    pub fn respond(input: &str) -> Option<String> {
        let mut lines = input.lines();
        let header = lines.next()?;
        let line = lines.next()?;
        if !line.starts_with("trace ") {
            return answer(input);
        }
        let mut args = header.split_whitespace();
        let world = World::new(args.next()?, args.next()?.parse().ok()?)?;
        let values: Vec<_> = line.split_whitespace().collect();
        let ["trace", x, v, t] = values.as_slice() else {
            return None;
        };
        let (x, v, t) = (number(x)?, number(v)?, number(t)?);
        if args.next().is_some() || lines.next().is_some() || x.abs() < 0.1 || t <= 0. || t > 1. {
            return None;
        }
        let mut samples = vec![format!("{x} {v}")];
        for i in 1..=32 {
            let (q, u) = world.endpoint(x, v, t * (i as f64 / 32.0))?;
            samples.push(format!("{q} {u}"));
        }
        Some(samples.join(" "))
    }
}

fn main() {
    use std::io::{self, Read};
    let mut request = String::new();
    if io::stdin().take(513).read_to_string(&mut request).is_ok() && request.len() <= 512 {
        if let Some(reply) = simulator::respond(&request) {
            println!("{reply}");
            return;
        }
    }
    std::process::exit(2);
}
