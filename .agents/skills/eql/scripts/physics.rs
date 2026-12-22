// One deterministic, dimensionless, unit-mass system per seed.
// The controller supplies a private initialization line, then one bounded request.
use std::io::{self, Read};

struct Generator(u64);
impl Generator {
    fn next(&mut self, n: u64) -> u64 {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let mut x = self.0;
        x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
        (x ^ (x >> 31)) % n
    }
    fn coefficient(&mut self) -> f64 {
        (self.next(16) + 1) as f64 / 8.0
    }
}

struct World {
    family: String,
    constant: f64,
    spring: f64,
    drag: f64,
    cubic: f64,
    quadratic_drag: f64,
    gravity: f64,
}

impl World {
    fn new(mode: &str, seed: u64) -> Option<Self> {
        let mut rng = Generator(seed);
        let family = if mode == "classical" {
            ["motion", "oscillator", "damped", "gravity"][rng.next(4) as usize]
        } else {
            mode
        };
        let mut w = Self {
            family: family.to_owned(),
            constant: 0.,
            spring: 0.,
            drag: 0.,
            cubic: 0.,
            quadratic_drag: 0.,
            gravity: 0.,
        };
        match family {
            "motion" => w.constant = -rng.coefficient(),
            "gravity" => w.gravity = rng.coefficient(),
            "oscillator" | "damped" => {
                w.spring = rng.coefficient();
                if family == "damped" {
                    w.drag = rng.coefficient();
                }
            }
            "random" => {
                w.cubic = rng.coefficient() / 4.;
                if rng.next(2) == 0 {
                    w.spring = rng.coefficient();
                } else {
                    w.constant = rng.coefficient() - 1.0625;
                }
                if rng.next(2) == 0 {
                    w.quadratic_drag = rng.coefficient() / 2.;
                } else {
                    w.drag = rng.coefficient();
                }
            }
            _ => return None,
        }
        Some(w)
    }

    fn acceleration(&self, x: f64, v: f64) -> f64 {
        let mut a = self.constant
            - self.spring * x
            - self.drag * v
            - self.cubic * x * x * x
            - self.quadratic_drag * v * v.abs();
        if self.gravity > 0. {
            a -= self.gravity * x.signum() / (x * x);
        }
        a
    }

    fn endpoint(&self, mut x: f64, mut v: f64, time: f64) -> Option<(f64, f64)> {
        // Fourth-order Runge-Kutta. Reject trajectories near the gravity singularity.
        let h = time / 1024.;
        for _ in 0..1024 {
            let a = self.acceleration(x, v);
            let v2 = v + h * a / 2.;
            let b = self.acceleration(x + h * v / 2., v2);
            let v3 = v + h * b / 2.;
            let c = self.acceleration(x + h * v2 / 2., v3);
            let v4 = v + h * c;
            let d = self.acceleration(x + h * v3, v4);
            x += h * (v + 2. * v2 + 2. * v3 + v4) / 6.;
            v += h * (a + 2. * b + 2. * c + d) / 6.;
            if !x.is_finite() || !v.is_finite() || (self.gravity > 0. && x.abs() < 0.1) {
                return None;
            }
        }
        Some((x, v))
    }
}

fn number(s: &str) -> Option<f64> {
    s.parse::<f64>()
        .ok()
        .filter(|v| v.is_finite() && v.abs() <= 10.)
}

fn answer(request: &str) -> Option<String> {
    let mut lines = request.lines();
    let mut init = lines.next()?.split_whitespace();
    let w = World::new(init.next()?, init.next()?.parse().ok()?)?;
    let query: Vec<_> = lines.next()?.split_whitespace().collect();
    if init.next().is_some() || lines.next().is_some() {
        return None;
    }
    match query.as_slice() {
        ["measure", x, v] => {
            let (x, v) = (number(x)?, number(v)?);
            if x.abs() < 0.1 {
                return None;
            }
            Some(w.acceleration(x, v).to_string())
        }
        ["endpoint", x, v, t] => {
            let (x, v, t) = (number(x)?, number(v)?, number(t)?);
            if x.abs() < 0.1 || t <= 0. || t > 1. {
                return None;
            }
            let (x, v) = w.endpoint(x, v, t)?;
            Some(format!("{x} {v}"))
        }
        ["reveal"] => Some(format!(
            "{} {} {} {} {} {} {}",
            w.family, w.constant, w.spring, w.drag, w.cubic, w.quadratic_drag, w.gravity
        )),
        _ => None,
    }
}

fn main() {
    let mut request = String::new();
    if io::stdin().take(513).read_to_string(&mut request).is_ok() && request.len() <= 512 {
        if let Some(reply) = answer(&request) {
            println!("{reply}");
            return;
        }
    }
    eprintln!("invalid laboratory request");
    std::process::exit(2);
}
