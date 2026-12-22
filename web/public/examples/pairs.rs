// A deliberately naive collision loop. Measure pairs, not elapsed time.
// rustc -O pairs.rs && ./pairs > pairs.csv
use std::hint::black_box;
fn main() {
    println!("objects,checks,split");
    for n in [
        10, 25, 50, 100, 125, 150, 175, 200, 250, 300, 400, 500, 800, 1000,
    ] {
        let mut checks = 0;
        for i in 0..n {
            for j in (i + 1)..n {
                black_box((i, j));
                checks += 1;
            }
        }
        let split = if n > 300 { "test" } else { "train" };
        println!("{n},{checks},{split}");
    }
}
