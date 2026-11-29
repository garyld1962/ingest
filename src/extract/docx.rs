//! DOCX text extraction.
//!
//! [inferred] Reads `word/document.xml` straight from the zip archive and
//! keeps heading levels and table rows as Markdown, because the downstream
//! chunker splits on headings and provenance depends on stable sections.
//! Serves FR-1 (document-extraction behaviour this work keeps unchanged)
//! and FR-2.

use anyhow::{Context, Result};
use quick_xml::events::Event;
use quick_xml::Reader;
use std::io::Read;
use std::path::Path;

/// Extract text from a DOCX file with heading structure preserved.
///
/// DOCX is a zip archive containing word/document.xml.
/// Paragraphs have style references (Heading1, Heading2, etc.)
/// that we convert to markdown heading markers for downstream chunking.
///
/// [inferred] Fails only when the file is not a zip or has no
/// `word/document.xml`. A missing or unreadable `styles.xml` yields no
/// heading styles, so every paragraph is emitted as body text; the built-in
/// `Heading1`..`Heading9` names apply only when `styles.xml` is read.
pub fn extract(path: &Path) -> Result<String> {
    let file = std::fs::File::open(path)
        .with_context(|| format!("Cannot open DOCX: {}", path.display()))?;

    let mut archive = zip::ZipArchive::new(file)
        .with_context(|| format!("Cannot read DOCX as zip: {}", path.display()))?;

    // Read the main document XML
    let mut doc_xml = String::new();
    {
        let mut entry = archive
            .by_name("word/document.xml")
            .with_context(|| format!("DOCX missing word/document.xml: {}", path.display()))?;
        entry.read_to_string(&mut doc_xml)?;
    }

    // Also try to read styles.xml to resolve style names
    let style_map = read_style_map(&mut archive);

    parse_document_xml(&doc_xml, &style_map)
}

/// Map style IDs to heading levels (e.g., "Heading1" → 1, "Heading2" → 2).
///
/// [inferred] Reads `w:outlineLvl` from each style so custom or localized
/// heading styles are recognised, then adds the standard `HeadingN` ids
/// without overriding what the document defines. A parse error stops
/// reading and keeps what was found so far rather than failing extraction.
/// A missing or unreadable `styles.xml` returns an empty map before the
/// standard ids are added, so no paragraph is treated as a heading.
fn read_style_map(
    archive: &mut zip::ZipArchive<std::fs::File>,
) -> std::collections::HashMap<String, u8> {
    let mut map = std::collections::HashMap::new();

    let Ok(mut entry) = archive.by_name("word/styles.xml") else {
        return map;
    };

    let mut xml = String::new();
    if entry.read_to_string(&mut xml).is_err() {
        return map;
    }

    // Parse style definitions to find heading styles
    let mut reader = Reader::from_str(&xml);
    let mut current_style_id = String::new();
    let mut in_style = false;

    loop {
        match reader.read_event() {
            Ok(Event::Start(ref e) | Event::Empty(ref e))
                if e.local_name().as_ref() == b"style" =>
            {
                current_style_id.clear();
                in_style = false;
                for attr in e.attributes().flatten() {
                    if attr.key.local_name().as_ref() == b"styleId" {
                        current_style_id = String::from_utf8_lossy(&attr.value).to_string();
                        in_style = true;
                    }
                }
            }
            Ok(Event::Start(ref e) | Event::Empty(ref e))
                if in_style && e.local_name().as_ref() == b"outlineLvl" =>
            {
                for attr in e.attributes().flatten() {
                    if attr.key.local_name().as_ref() == b"val" {
                        if let Ok(level) = String::from_utf8_lossy(&attr.value).parse::<u8>() {
                            // outlineLvl is 0-based, headings are 1-based
                            map.insert(current_style_id.clone(), level + 1);
                        }
                    }
                }
            }
            Ok(Event::Eof) => break,
            Err(_) => break,
            _ => {}
        }
    }

    // Also handle common style IDs that map directly
    for i in 1..=9u8 {
        let key = format!("Heading{}", i);
        map.entry(key).or_insert(i);
    }

    map
}

/// Parse word/document.xml, extracting paragraphs with heading markers.
///
/// [inferred] A streaming state machine over quick-xml events, so large
/// documents are never held as a DOM. Headings become `#` lines, other
/// paragraphs are separated by blank lines, and each table row becomes one
/// pipe-delimited line. Malformed XML logs a warning and returns the text
/// read so far, preferring partial content to none.
fn parse_document_xml(
    xml: &str,
    style_map: &std::collections::HashMap<String, u8>,
) -> Result<String> {
    let mut reader = Reader::from_str(xml);
    let mut output = String::new();

    let mut in_paragraph = false;
    let mut in_run = false;
    let mut in_text = false;
    let mut current_paragraph = String::new();
    let mut current_heading_level: Option<u8> = None;
    let mut _in_table = false;
    let mut table_row_cells: Vec<String> = Vec::new();
    let mut in_table_cell = false;
    // A table cell may hold several paragraphs; collect them all and join at
    // </w:tc>. Reading `current_paragraph` there instead would keep only the
    // last one, because it is cleared at every <w:p>.
    let mut current_cell_paragraphs: Vec<String> = Vec::new();

    loop {
        match reader.read_event() {
            Ok(Event::Start(ref e)) => {
                let name = e.local_name();
                match name.as_ref() {
                    b"p" => {
                        in_paragraph = true;
                        current_paragraph.clear();
                        current_heading_level = None;
                    }
                    b"r" => {
                        in_run = true;
                    }
                    b"t" => {
                        if in_run {
                            in_text = true;
                        }
                    }
                    b"tbl" => {
                        _in_table = true;
                    }
                    b"tr" => {
                        table_row_cells.clear();
                    }
                    b"tc" => {
                        in_table_cell = true;
                        current_cell_paragraphs.clear();
                    }
                    b"pStyle" if in_paragraph => {
                        // Check if this paragraph has a heading style
                        for attr in e.attributes().flatten() {
                            if attr.key.local_name().as_ref() == b"val" {
                                let style_id = String::from_utf8_lossy(&attr.value).to_string();
                                if let Some(&level) = style_map.get(&style_id) {
                                    current_heading_level = Some(level);
                                }
                            }
                        }
                    }
                    _ => {}
                }
            }
            Ok(Event::Empty(ref e)) => {
                let name = e.local_name();
                match name.as_ref() {
                    b"pStyle" if in_paragraph => {
                        for attr in e.attributes().flatten() {
                            if attr.key.local_name().as_ref() == b"val" {
                                let style_id = String::from_utf8_lossy(&attr.value).to_string();
                                if let Some(&level) = style_map.get(&style_id) {
                                    current_heading_level = Some(level);
                                }
                            }
                        }
                    }
                    b"br" if in_run => {
                        current_paragraph.push('\n');
                    }
                    b"tab" if in_run => {
                        current_paragraph.push('\t');
                    }
                    _ => {}
                }
            }
            Ok(Event::Text(ref e)) if in_text => {
                if let Ok(text) = e.unescape() {
                    current_paragraph.push_str(&text);
                }
            }
            Ok(Event::End(ref e)) => {
                let name = e.local_name();
                match name.as_ref() {
                    b"t" => {
                        in_text = false;
                    }
                    b"r" => {
                        in_run = false;
                    }
                    b"p" => {
                        in_paragraph = false;
                        let trimmed = current_paragraph.trim();
                        if !trimmed.is_empty() {
                            if in_table_cell {
                                // Collect cell content, don't emit yet.
                                current_cell_paragraphs.push(trimmed.to_string());
                            } else if let Some(level) = current_heading_level {
                                let hashes = "#".repeat(level as usize);
                                output.push_str(&format!("\n{} {}\n\n", hashes, trimmed));
                            } else {
                                output.push_str(trimmed);
                                output.push_str("\n\n");
                            }
                        }
                    }
                    b"tc" => {
                        in_table_cell = false;
                        // Space-joined: the cell becomes one markdown table
                        // field, and a newline would break the row.
                        table_row_cells.push(current_cell_paragraphs.join(" "));
                        current_cell_paragraphs.clear();
                    }
                    b"tr" => {
                        if !table_row_cells.is_empty()
                            && table_row_cells.iter().any(|c| !c.is_empty())
                        {
                            output.push_str("| ");
                            output.push_str(&table_row_cells.join(" | "));
                            output.push_str(" |\n");
                        }
                        table_row_cells.clear();
                    }
                    b"tbl" => {
                        _in_table = false;
                        output.push('\n');
                    }
                    _ => {}
                }
            }
            Ok(Event::Eof) => break,
            Err(e) => {
                eprintln!("WARNING: XML parse error in DOCX: {}", e);
                break;
            }
            _ => {}
        }
    }

    Ok(output)
}
