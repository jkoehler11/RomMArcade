//! One look for the platform logos, which IGDB has as black boxes, white
//! labels and wide wordmarks: the backing is cleared, and the mark is fitted
//! on a transparent 320x120 tile, lifted when it would vanish on a dark card.

use image::imageops::{self, FilterType};
use image::{Rgba, Rgba32FImage, RgbaImage};

const TILE: (u32, u32) = (320, 120);
const MARK: (u32, u32) = (288, 96);
/// More than this gains nothing at the tile's size.
const WORK: u32 = 520;

/// Shrink to fit a box, keeping the shape.  The colour under transparent
/// pixels must not bleed into the edges, so it is weighed by its alpha.
fn fit(image: &RgbaImage, (width, height): (u32, u32)) -> RgbaImage {
    let (w, h) = image.dimensions();
    let scale = f64::min(width as f64 / w as f64, height as f64 / h as f64);
    if scale >= 1.0 {
        return image.clone();
    }
    let size = |side: u32| ((side as f64 * scale).round() as u32).max(1);
    let weighed = Rgba32FImage::from_fn(w, h, |x, y| {
        let [r, g, b, a] = image.get_pixel(x, y).0.map(|value| value as f32 / 255.0);
        Rgba([r * a, g * a, b * a, a])
    });
    let small = imageops::resize(&weighed, size(w), size(h), FilterType::Lanczos3);
    RgbaImage::from_fn(small.width(), small.height(), |x, y| {
        let [r, g, b, a] = small.get_pixel(x, y).0;
        let byte = |value: f32| (value * 255.0).round().clamp(0.0, 255.0) as u8;
        let plain = |value: f32| if a > 0.0 { byte(value / a) } else { 0 };
        Rgba([plain(r), plain(g), plain(b), byte(a)])
    })
}

fn grey(pixel: &Rgba<u8>) -> u32 {
    let [r, g, b, _] = pixel.0.map(u32::from);
    (299 * r + 587 * g + 114 * b) / 1000
}

/// The middle colour of the corners, each read on its own first.
fn backing(image: &RgbaImage) -> [u8; 3] {
    let (w, h) = image.dimensions();
    let patch = (w.min(h) / 16).max(4);
    let corners = [
        (0, 0),
        (w - patch, 0),
        (0, h - patch),
        (w - patch, h - patch),
    ];
    [0, 1, 2].map(|channel| {
        let sum: u32 = corners
            .iter()
            .map(|(left, top)| {
                let view = imageops::crop_imm(image, *left, *top, patch, patch).to_image();
                let mut values: Vec<u8> = view.pixels().map(|pixel| pixel.0[channel]).collect();
                values.sort_unstable();
                u32::from(values[values.len() / 2])
            })
            .sum();
        (sum / 4) as u8
    })
}

/// Make everything transparent that the edges reach without a visible step.
fn clear_backing(image: &mut RgbaImage) {
    let (w, h) = image.dimensions();
    let (right, bottom) = (w - 1, h - 1);
    for start in [
        (0, 0),
        (right, 0),
        (0, bottom),
        (right, bottom),
        (w / 2, 0),
        (w / 2, bottom),
        (0, h / 2),
        (right, h / 2),
    ] {
        let seed = *image.get_pixel(start.0, start.1);
        let mut next = vec![start];
        while let Some((x, y)) = next.pop() {
            let pixel = image.get_pixel_mut(x, y);
            let step: u32 = (0..3)
                .map(|channel| u32::from(pixel.0[channel].abs_diff(seed.0[channel])))
                .sum();
            if pixel.0[3] == 0 || step > 16 {
                continue;
            }
            pixel.0[3] = 0;
            if x > 0 {
                next.push((x - 1, y));
            }
            if y > 0 {
                next.push((x, y - 1));
            }
            if x < right {
                next.push((x + 1, y));
            }
            if y < bottom {
                next.push((x, y + 1));
            }
        }
    }
}

/// The tile as a PNG, or nothing for art that is best left alone.
pub fn tile(data: &[u8]) -> Option<Vec<u8>> {
    let mut source = image::load_from_memory(data).ok()?.to_rgba8();
    // What is transparent already counts as black, as RomM's own page shows it.
    for pixel in source.pixels_mut() {
        pixel.0[3] = 255;
    }
    let mut art = fit(&source, (WORK, WORK));
    let (w, h) = art.dimensions();
    if w < 8 || h < 8 {
        return None;
    }
    let back = backing(&art);
    let (low, high) = (*back.iter().min()?, *back.iter().max()?);
    let (dark, light, mid) = (high < 60, low > 195, (90..=175).contains(&high));
    if high - low > 12 || !(dark || light || mid) {
        // A coloured backdrop is part of the artwork.
        return None;
    }
    clear_backing(&mut art);
    let pixels = f64::from(w * h);
    let shown = art.pixels().filter(|pixel| pixel.0[3] > 0).count() as f64;
    if shown * 255.0 < pixels * 8.0 {
        return None;
    }
    // A large white plate inside is a glaring square on a dark card.
    let whites = art.pixels().filter(|pixel| grey(pixel) >= 228).count() as f64;
    if !light && whites / pixels > if mid { 0.30 } else { 0.55 } {
        for pixel in art.pixels_mut().filter(|pixel| grey(pixel) >= 228) {
            pixel.0[3] = 0;
        }
    }
    let seen: Vec<(u32, u32, u32)> = art
        .enumerate_pixels()
        .filter(|(_, _, pixel)| pixel.0[3] > 0)
        .map(|(x, y, pixel)| (x, y, grey(pixel)))
        .collect();
    let left = seen.iter().map(|at| at.0).min()?;
    let right = seen.iter().map(|at| at.0).max()?;
    let top = seen.iter().map(|at| at.1).min()?;
    let bottom = seen.iter().map(|at| at.1).max()?;
    let sum: f64 = seen.iter().map(|at| f64::from(at.2)).sum();
    let mean = sum / seen.len() as f64 / 255.0;
    if mean > 0.0 && mean < 0.44 {
        let lift = (0.58 / mean).min(3.4);
        for pixel in art.pixels_mut() {
            for value in &mut pixel.0[..3] {
                *value = (f64::from(*value) * lift).min(255.0) as u8;
            }
        }
    }
    let mark = imageops::crop_imm(&art, left, top, right - left + 1, bottom - top + 1).to_image();
    let mark = fit(&mark, MARK);
    let mut tile = RgbaImage::new(TILE.0, TILE.1);
    let x = (TILE.0 - mark.width()) / 2;
    let y = (TILE.1 - mark.height()) / 2;
    imageops::replace(&mut tile, &mark, x.into(), y.into());
    let mut out = std::io::Cursor::new(Vec::new());
    tile.write_to(&mut out, image::ImageFormat::Png).ok()?;
    Some(out.into_inner())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn png(image: &RgbaImage) -> Vec<u8> {
        let mut out = std::io::Cursor::new(Vec::new());
        image.write_to(&mut out, image::ImageFormat::Png).unwrap();
        out.into_inner()
    }

    fn boxed(back: [u8; 4], mark: [u8; 4]) -> Vec<u8> {
        png(&RgbaImage::from_fn(200, 100, |x, y| {
            let inside = (60..140).contains(&x) && (30..70).contains(&y);
            Rgba(if inside { mark } else { back })
        }))
    }

    #[test]
    fn a_black_box_goes_and_a_dark_mark_is_lifted() {
        let data = tile(&boxed([0, 0, 0, 255], [60, 0, 60, 255])).unwrap();
        let tile = image::load_from_memory(&data).unwrap().to_rgba8();
        assert_eq!(tile.dimensions(), TILE);
        assert_eq!(tile.get_pixel(0, 0).0[3], 0);
        let middle = tile.get_pixel(160, 60).0;
        assert_eq!(middle[3], 255);
        assert!(middle[0] > 150, "{middle:?}");
    }

    #[test]
    fn a_coloured_backdrop_and_a_blank_picture_are_left_alone() {
        assert!(tile(&boxed([200, 20, 20, 255], [255; 4])).is_none());
        assert!(tile(&boxed([0, 0, 0, 255], [0, 0, 0, 255])).is_none());
        assert!(tile(b"<svg xmlns=''/>").is_none());
    }
}
