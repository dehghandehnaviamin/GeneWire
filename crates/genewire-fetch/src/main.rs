//! `genewire-fetch --config PATH`: see the library documentation and
//! RFC 0009. Installed in the `genewire` package directory beside the
//! `genewire-bam-filter` decoder it supervises.

fn main() {
    std::process::exit(genewire_fetch::run());
}
