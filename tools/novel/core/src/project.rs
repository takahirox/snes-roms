use crate::{Format, Result, image_type};
use image::{ImageFormat, ImageReader, Limits};
use std::collections::BTreeMap;
use std::io::{Cursor, Read, Write};
use std::sync::OnceLock;
use zip::{CompressionMethod, ZipArchive, ZipWriter, write::SimpleFileOptions};

pub const MAX_PROJECT_BYTES: usize = 256 * 1024 * 1024;
pub const MAX_FILE_BYTES: usize = 32 * 1024 * 1024;
const MAX_FILES: usize = 4096;

#[derive(Default)]
pub struct Project {
    files: BTreeMap<String, ProjectFile>,
    size: usize,
}

struct ProjectFile {
    bytes: Vec<u8>,
    image_check: OnceLock<Result<()>>,
}

impl Project {
    pub fn paths(&self) -> impl Iterator<Item = &str> {
        self.files.keys().map(String::as_str)
    }

    pub fn bytes(&self, path: &str) -> Option<&[u8]> {
        self.files.get(path).map(|file| file.bytes.as_slice())
    }

    pub fn check_image(&self, path: &str) -> Result<()> {
        let file = self.files.get(path).ok_or("Image is missing")?;
        // Reuse the result while the file bytes stay unchanged, including across edits.
        file.image_check
            .get_or_init(|| {
                let format = match image_type(path) {
                    Some("image/png") => ImageFormat::Png,
                    Some("image/jpeg") => ImageFormat::Jpeg,
                    Some("image/webp") => ImageFormat::WebP,
                    _ => return Err("Unsupported image format".into()),
                };
                let mut reader = ImageReader::with_format(Cursor::new(&file.bytes), format);
                let mut limits = Limits::default();
                limits.max_alloc = Some(128 * 1024 * 1024);
                reader.limits(limits);
                reader.decode().map(|_| ()).map_err(|err| err.to_string())
            })
            .clone()
    }

    pub fn text(&self, path: &str) -> Result<&str> {
        let bytes = self
            .bytes(path)
            .ok_or_else(|| format!("Missing file {path}"))?;
        std::str::from_utf8(bytes).map_err(|_| format!("{path} is not UTF-8"))
    }

    pub fn insert(&mut self, path: String, bytes: Vec<u8>) -> Result<()> {
        if self.files.contains_key(&path) {
            return Err(format!("Duplicate project path {path}"));
        }
        self.store(path, bytes)
    }

    pub fn replace_text(&mut self, path: &str, text: String) -> Result<()> {
        self.text(path)?;
        self.store(path.to_owned(), text.into_bytes())
    }

    fn store(&mut self, path: String, bytes: Vec<u8>) -> Result<()> {
        if !safe_path(&path) {
            return Err(format!("Invalid project path {path:?}"));
        }
        let previous = self.bytes(&path).map_or(0, <[u8]>::len);
        let size = self.size - previous + bytes.len();
        if bytes.len() > MAX_FILE_BYTES
            || size > MAX_PROJECT_BYTES
            || (self.files.len() >= MAX_FILES && !self.files.contains_key(&path))
        {
            return Err(format!("Project size limit exceeded at {path}"));
        }
        self.files.insert(
            path,
            ProjectFile {
                bytes,
                image_check: OnceLock::new(),
            },
        );
        self.size = size;
        Ok(())
    }

    pub fn from_zip(format: &dyn Format, bytes: &[u8]) -> Result<Self> {
        if bytes.len() > MAX_PROJECT_BYTES + MAX_FILES * 1024 {
            return Err("ZIP is too large".into());
        }
        let mut archive = ZipArchive::new(Cursor::new(bytes)).map_err(zip_error)?;
        // zip indexes entries by name. Count the raw records so duplicates cannot
        // replace a file silently, including duplicates of directory entries.
        let directory = bytes
            .get(archive.central_directory_start() as usize..)
            .ok_or("ZIP central directory is outside the file")?;
        if archive.len() > MAX_FILES || !record_count_matches(directory, archive.len()) {
            return Err("ZIP contains duplicate paths or too many entries".into());
        }
        let mut project = Self::default();
        for index in 0..archive.len() {
            let mut entry = archive.by_index(index).map_err(zip_error)?;
            if entry.is_dir() {
                continue;
            }
            let path = entry.name().to_owned();
            if !safe_path(&path) || !entry.is_file() {
                return Err(format!("Unsupported ZIP entry {path:?}"));
            }
            if !format.accept_path(&path) {
                continue;
            }
            let limit = MAX_FILE_BYTES.min(MAX_PROJECT_BYTES - project.size);
            if entry.size() > limit as u64 {
                return Err(format!("Project size limit exceeded at {path}"));
            }
            let mut data = Vec::new();
            (&mut entry)
                .take(limit as u64 + 1)
                .read_to_end(&mut data)
                .map_err(zip_error)?;
            project.insert(path, data)?;
        }
        Ok(project)
    }

    pub fn to_zip(&self) -> Result<Vec<u8>> {
        let mut archive = ZipWriter::new(Cursor::new(Vec::new()));
        for (path, file) in &self.files {
            archive
                .start_file(
                    path,
                    SimpleFileOptions::default()
                        .compression_method(CompressionMethod::Stored)
                        .last_modified_time(zip::DateTime::default())
                        .unix_permissions(0o644),
                )
                .map_err(zip_error)?;
            archive.write_all(&file.bytes).map_err(zip_error)?;
        }
        Ok(archive.finish().map_err(zip_error)?.into_inner())
    }

    pub fn revision(&self) -> Result<String> {
        // An ordered manifest avoids copying the assets when fingerprinting a project.
        let files: BTreeMap<_, _> = self
            .files
            .iter()
            .map(|(path, file)| (path, studio_core::fingerprint(&file.bytes)))
            .collect();
        Ok(studio_core::fingerprint(&json(&files)?))
    }
}

pub fn json<T: serde::Serialize>(value: &T) -> Result<Vec<u8>> {
    studio_core::json(value).map_err(|error| error.to_string())
}

fn zip_error(error: impl std::fmt::Display) -> String {
    format!("ZIP: {error}")
}

pub fn safe_path(path: &str) -> bool {
    !path.is_empty()
        && path.len() <= 1024
        && !path.contains(['\\', ':'])
        && !path.chars().any(char::is_control)
        && path.split('/').all(|part| !matches!(part, "" | "." | ".."))
}

fn record_count_matches(mut directory: &[u8], expected: usize) -> bool {
    for _ in 0..expected {
        if !directory.starts_with(b"PK\x01\x02") || directory.len() < 46 {
            return false;
        }
        let extra: usize = directory[28..34]
            .as_chunks::<2>()
            .0
            .iter()
            .map(|&bytes| usize::from(u16::from_le_bytes(bytes)))
            .sum();
        let Some(rest) = directory.get(46 + extra..) else {
            return false;
        };
        directory = rest;
    }
    !directory.starts_with(b"PK\x01\x02")
}

impl Project {
    pub fn merge(&mut self, other: &mut Self) -> Result<()> {
        if self.size + other.size > MAX_PROJECT_BYTES
            || self.files.len() + other.files.len() > MAX_FILES
        {
            return Err("Project size limit exceeded".into());
        }
        if let Some(path) = other.paths().find(|path| self.files.contains_key(*path)) {
            return Err(format!("Duplicate project path {path}"));
        }
        self.files.append(&mut other.files);
        self.size += std::mem::take(&mut other.size);
        Ok(())
    }
}
