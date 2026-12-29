#include "StdAfx.h"
#include "crxdocman.h"
#include "crxedcds.h"
#include <oleauto.h>
#include "dbents.h"
#include "dbdim.h"
#include "dbsymtb.h"
#include "dbPartNo.h"
#include "dbmtext.h"
#include "CrxDbBomGlobals.h"
#include "dbDataTable.h"
#include <cwchar>
#include <algorithm>
#include <cmath>
#include <atomic>
#include <iomanip>
#include <locale>
#include <memory>
#include <sstream>
#include <string>
#include <vector>
#include <set>
#include <map>
#include "gemat3d.h"
#include "geline3d.h"

namespace {
struct QueryError { std::string reason; };
void check(CDraft::ErrorStatus code, const char* stage) {
    if (code != CDraft::eOk)
        throw QueryError{std::string(stage) + '_' + std::to_string(static_cast<int>(code))};
}
struct Close { template<class T> void operator()(T* obj) const { if (obj) obj->close(); } };
std::string quote(const wchar_t* text) {
    if (!text) return "null";
    std::ostringstream out;
    out << '"' << std::hex << std::setfill('0');
    while (*text) {
        const wchar_t c = *text++;
        if (c < 32 || c > 126) out << "\\u" << std::setw(4) << static_cast<unsigned>(c);
        else { if (c == '"' || c == '\\') out << '\\'; out << static_cast<char>(c); }
    }
    out << '"';
    return out.str();
}
std::wstring query_space_name(CRxDbDatabase& database, const CRxDbBlockTableRecord& space) {
    // These CAXA 2027 CRX APIs return BSTRs via CxCHAR* out parameters.
    using Name = std::unique_ptr<CxCHAR, decltype(&SysFreeString)>;
    CxCHAR* value = nullptr;
    auto status = space.getName(value);
    const Name storage_name(value, &SysFreeString);
    check(status, "get_current_space_name");
    if (!value) throw QueryError{"current_space_name_unavailable"};
    if (std::wcsncmp(value, L"*SpaceBlock_", 12) != 0) return value;

    CRxDbPaperTable* raw = nullptr;
    check(database.getPaperTable(raw, CRxDb::kForRead), "open_paper_table");
    if (!raw) throw QueryError{"paper_table_unavailable"};
    const std::unique_ptr<CRxDbPaperTable, Close> papers(raw);
    // The active paper and its geometry block have different CRX object IDs.
    const auto current_paper_id = papers->CurrentPaperId();
    if (current_paper_id.isNull()) throw QueryError{"current_paper_unavailable"};
    for (int i = 0, count = papers->getPaperCount(); i < count; ++i) {
        CxCHAR* paper = nullptr;
        status = papers->getPaperNameByIndex(i, paper);
        const Name paper_name(paper, &SysFreeString);
        check(status, "get_paper_name");
        if (!paper) throw QueryError{"paper_name_unavailable"};
        CRxDbObjectId paper_id;
        check(papers->getAt(paper, paper_id), "lookup_paper");
        if (paper_id == current_paper_id) return paper;
    }
    throw QueryError{"current_paper_not_found"};
}
}

// Run synchronously on CAXA's main thread. CRX object opens are read-only;
// the explicit document lock is not implemented by CAXA 2027.
std::string query_current_circles() {
    try {
        auto manager = crxDocManager;
        if (!manager || !manager->isApplicationContext())
            return "\"state\":\"not_started\",\"reason\":\"application_context_unavailable\"";
        auto document = manager->mdiActiveDocument();
        if (!document) return "\"state\":\"no_active_document\"";
        auto database = document->database();
        if (!database) return "\"state\":\"not_started\",\"reason\":\"drawing_database_unavailable\"";
        CRxDbBlockTableRecord* record = nullptr;
        const auto space_id = database->currentSpaceId();
        check(crxdbOpenObject(record, space_id, CRxDb::kForRead), "open_current_space");
        if (!record) throw QueryError{"current_space_unavailable"};
        const std::unique_ptr<CRxDbBlockTableRecord, Close> space(record);
        const auto space_name = query_space_name(*database, *space);
        CRxDbBlockTableRecordIterator* raw = nullptr;
        check(space->newIterator(raw, true, true), "current_space_iterator");
        if (!raw) throw QueryError{"iterator_unavailable"};
        const std::unique_ptr<CRxDbBlockTableRecordIterator> it(raw);
        unsigned scanned = 0, count = 0;
        std::ostringstream result;
        result.imbue(std::locale::classic());
        result << "\"state\":\"queried\",\"document_title\":" << quote(document->docTitle())
               << ",\"document_path\":" << quote(document->fileName())
               << ",\"space_name\":" << quote(space_name.c_str())
               << ",\"scope\":\"current_space_direct_entities\",\"units\":\"drawing_units\",\"circles\":["
               << std::setprecision(17);
        for (; !it->done() && scanned < 4096 && count < 64; it->step()) {
            ++scanned;
            CRxDbEntity* entity = nullptr;
            check(it->getEntity(entity, CRxDb::kForRead), "read_entity");
            if (!entity) throw QueryError{"entity_unavailable"};
            const std::unique_ptr<CRxDbEntity, Close> hold(entity);
            auto circle = CRxDbCircle::cast(entity);
            if (!circle) continue;
            const auto p = circle->center();
            const double radius = circle->radius();
            if (!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z) || !std::isfinite(radius))
                throw QueryError{"non_finite_circle_geometry"};
            if (count++) result << ',';
            result << "{\"center\":[" << p.x << ',' << p.y << ',' << p.z << "],\"radius\":" << radius << '}';
        }
        result << "],\"scanned_entities\":" << scanned << ",\"truncated\":" << (it->done() ? "false" : "true");
        return result.str();
    } catch (const QueryError& error) {
        return std::string("\"state\":\"failed\",\"reason\":\"") + error.reason + '"';
    } catch (...) {
        return "\"state\":\"failed\",\"reason\":\"host_exception\"";
    }
}

std::string open_exb(const std::wstring& path) {
    try {
        auto manager = crxDocManager;
        if (!manager || !manager->isApplicationContext())
            return "\"state\":\"not_started\",\"reason\":\"application_context_unavailable\"";
        auto expected = [&](CRxApDocument* document) {
            const auto name = document ? document->fileName() : nullptr;
            return name && CompareStringOrdinal(name, -1, path.c_str(), -1, TRUE) == CSTR_EQUAL;
        };
        const auto frame = crxMainWnd();
        if (!frame || !IsWindowEnabled(frame))
            return "\"state\":\"not_started\",\"reason\":\"host_window_unavailable_or_modal\"";
        auto active = manager->mdiActiveDocument();
        auto existing = expected(active) ? active : nullptr;
        if (!existing) {
            const std::unique_ptr<CRxApDocumentIterator> docs(manager->newAcApDocumentIterator());
            if (!docs) return "\"state\":\"not_started\",\"reason\":\"document_list_unavailable\"";
            for (; !docs->done(); docs->step()) {
                auto doc = docs->document();
                if (expected(doc)) { existing = doc; break; }
            }
        }
        if (!existing || active != existing) {
            const auto attrs = GetFileAttributesW(path.c_str());
            if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_DEVICE)))
                return "\"state\":\"not_started\",\"reason\":\"exb_file_unavailable\"";
            // CAXA 2027 implements path-based open, but not activateDocument.
            check(manager->appContextOpenDocument(path.c_str()), "open_exb");
        }
        active = manager->mdiActiveDocument();
        const auto active_path = quote(active ? active->fileName() : nullptr);
        if (!expected(active) || (existing && active != existing))
            return "\"state\":\"failed\",\"reason\":\"active_document_not_confirmed\",\"document_path\":" + active_path;
        return std::string("\"state\":\"opened\",\"already_open\":") + (existing ? "true" : "false") +
               ",\"document_path\":" + active_path;
    } catch (const QueryError& error) {
        return std::string("\"state\":\"failed\",\"reason\":\"") + error.reason + '"';
    } catch (...) {
        return "\"state\":\"failed\",\"reason\":\"host_exception\"";
    }
}

namespace {
void check_size(std::ostringstream& out) {
    if (out.tellp() > std::streampos(260000)) throw QueryError{"sheet_reply_too_large"};
}

void field_list(std::ostringstream& out, CRxDbPaperTableRecord& page, bool title) {
    CRxAttCollInfoObject* raw = nullptr;
    if (title) page.getTitleInfo(&raw); else page.getFrameInfo(&raw);
    if (!raw) { out << "null"; return; }
    auto release = [&](CRxAttCollInfoObject* p) { page.ReleaseAttCollInfoObject(p); };
    std::unique_ptr<CRxAttCollInfoObject, decltype(release)> fields(raw, release);
    int count = fields->getAttributesCount();
    if (count < 0 || count > 512) throw QueryError{"invalid_field_count"};
    out << '[';
    for (int i = 0; i < count; ++i) {
        CxCHAR* name = nullptr; CxCHAR* value = nullptr;
        fields->getAttributeName(name, i);
        if (!name) throw QueryError{"field_name_unavailable"};
        const std::wstring key(name);
        fields->getAttributeValue(value, key.c_str());
        if (i) out << ',';
        out << "{\"index\":" << i << ",\"name\":" << quote(key.c_str()) << ",\"value\":" << quote(value) << '}';
        check_size(out);
    }
    out << ']';
}

struct ReleaseBom {
    CRxDbPaperTableRecord& page;
    void operator()(CRxTableInfoObject* p) const { page.ReleaseTableInfoObject(p); }
};
std::unique_ptr<CRxTableInfoObject, ReleaseBom> open_bom(CRxDbPaperTableRecord& page) {
    CRxTableInfoObject* raw = nullptr;
    page.getBomInfo(&raw);
    std::unique_ptr<CRxTableInfoObject, ReleaseBom> table(raw, ReleaseBom{page});
    if (!table) return table;
    const int rows = table->getRowCount(), cols = table->getColCount();
    if (rows < 0 || cols < 0 || rows > 4096 || cols > 128 || rows * cols > 32768 || (rows && !cols))
        throw QueryError{"unsupported_bom_size"};
    return table;
}

void bom_table(std::ostringstream& out, CRxDbPaperTableRecord& page) {
    const auto table = open_bom(page);
    if (!table) { out << "null"; return; }
    const int rows = table->getRowCount(), cols = table->getColCount();
    out << "{\"headers\":[";
    for (int c = 0; c < cols; ++c) {
        CxCHAR* value = nullptr;
        table->getBomHeaderAt(c, value);
        if (c) out << ',';
        out << quote(value);
    }
    out << "],\"rows\":[";
    for (int r = 0; r < rows; ++r) {
        if (r) out << ',';
        out << '[';
        for (int c = 0; c < cols; ++c) {
            CxCHAR* value = nullptr;
            table->getBomItemAt(r, c, value);
            if (c) out << ',';
            out << quote(value);
        }
        out << ']';
        check_size(out);
    }
    out << "]}";
}

void callouts(std::ostringstream& out, CRxDbBlockTableRecord& space) {
    CRxDbBlockTableRecordIterator* raw = nullptr;
    check(space.newIterator(raw, true, true), "sheet_iterator");
    if (!raw) throw QueryError{"iterator_unavailable"};
    std::unique_ptr<CRxDbBlockTableRecordIterator> it(raw);
    int scanned = 0, groups = 0;
    out << '[';
    for (; !it->done() && scanned < 8192; it->step(), ++scanned) {
        CRxDbEntity* entity = nullptr;
        check(it->getEntity(entity, CRxDb::kForRead), "read_sheet_entity");
        if (!entity) throw QueryError{"entity_unavailable"};
        const std::unique_ptr<CRxDbEntity, Close> hold(entity);
        auto number = CRxDbPartNo::cast(entity);
        if (!number) continue;
        if (groups++) out << ',';
        out << '[';
#if defined(CAXA_CRX_2025)
        // CAXA 2025 CRX SDK does not expose CRxDbPartNo::getPartItemCount/getPartItemTxtAt.
        // Extract callout labels via CRxDbEntity::explode(), matching design.inc's displayed_numbers().
        CRxDbVoidPtrArray objects;
        const auto exploded = number->explode(objects);
        if (objects.length() < 0 || objects.length() > 4096) throw QueryError{"invalid_part_number_count"};
        int texts = 0;
        for (int i = 0; i < objects.length(); ++i) {
            const std::unique_ptr<CRxDbEntity, Close> part(static_cast<CRxDbEntity*>(objects[i]));
            if (!part || exploded != CDraft::eOk) continue;
            if (auto text = CRxDbText::cast(part.get())) {
                if (texts++) out << ',';
                out << quote(text->textString());
            } else if (auto mtext = CRxDbMText::cast(part.get())) {
                if (texts++) out << ',';
                out << quote(mtext->contents());
            }
        }
#else
        int n = number->getPartItemCount();
        if (n < 0 || n > 512) throw QueryError{"invalid_part_number_count"};
        for (int i = 0; i < n; ++i) {
            if (i) out << ',';
            out << quote(number->getPartItemTxtAt(i));
        }
#endif
        out << ']';
        check_size(out);
    }
    out << "],\"scanned_entities\":" << scanned << ",\"callouts_truncated\":" << (it->done() ? "false" : "true");
}

#include "design.inc"
#include "drawing.inc"
#include "engineering.inc"

// Only call immediately after loading this particular database. getPaperSize alone
// is not reliable when a different document has subsequently been loaded.
std::string paper_snapshot(CRxDbDatabase& db, const wchar_t* path, std::wstring& paper, bool& landscape) {
    CRxDbPaperTable* raw = nullptr;
    check(db.getPaperTable(raw, CRxDb::kForRead), "open_paper_table");
    if (!raw) throw QueryError{"paper_table_unavailable"};
    const std::unique_ptr<CRxDbPaperTable, Close> papers(raw);
    if (papers->getPaperCount() != 1) throw QueryError{"single_paper_required"};
    CRxDbPaperTableRecord* record = nullptr;
    check(crxdbOpenObject(record, papers->CurrentPaperId(), CRxDb::kForRead), "open_paper");
    if (!record) throw QueryError{"paper_record_unavailable"};
    const std::unique_ptr<CRxDbPaperTableRecord, Close> page(record);
    CDraft::PaperSizeDescription size = CDraft::ePaperSizeCustom;
    CDraft::Paper_Direction direction = {};
    double w = 0, h = 0, scale = 0;
    LONG longer = -1;
    page->getPaperSizeDescription(size);
    page->getPaperDirection(direction);
    page->getPaperLongerQuot(longer);
    page->getPaperScale(scale);
    page->getPaperSize(w, h);
    if (size < CDraft::ePaperSizeA0 || size > CDraft::ePaperSizeA4 || (size - 6000) % 10 || longer != 0 ||
        (direction != CDraft::ePaperDirHor && direction != CDraft::ePaperDirVer)) throw QueryError{"unsupported_paper"};
    paper = L"A" + std::to_wstring((size - 6000) / 10);
    landscape = direction == CDraft::ePaperDirHor;
    if (!std::isfinite(w) || !std::isfinite(h) || !std::isfinite(scale) || w <= 0 || h <= 0 || scale <= 0)
        throw QueryError{"invalid_paper_size"};
    std::ostringstream out;
    out.imbue(std::locale::classic());
    out << std::setprecision(17) << "\"state\":\"sheet_read\",\"document_path\":" << quote(path)
        << ",\"paper_count\":1,\"paper_code\":" << size << ",\"direction\":" << direction
        << ",\"longer\":" << longer << ",\"paper_scale\":" << scale
        << ",\"paper_mm\":[" << w << ',' << h << ']';
    return out.str();
}

std::string sheet_snapshot(CRxDbDatabase* db, const wchar_t* filename, bool design = false) {
    auto id = db->currentSpaceId();
    CRxDbBlockTableRecord* block = nullptr;
    check(crxdbOpenObject(block, id, CRxDb::kForRead), "open_sheet_space");
    if (!block) throw QueryError{"current_space_unavailable"};
    const std::unique_ptr<CRxDbBlockTableRecord, Close> space(block);
    const auto name = query_space_name(*db, *space);
    CRxDbPaperTable* raw = nullptr;
    check(db->getPaperTable(raw, CRxDb::kForRead), "open_sheet_table");
    if (!raw) throw QueryError{"paper_table_unavailable"};
    const std::unique_ptr<CRxDbPaperTable, Close> papers(raw);
    CRxDbPaperTableRecord* record = nullptr;
    check(papers->getAt(name.c_str(), record, CRxDb::kForRead), "open_sheet_page");
    if (!record) throw QueryError{"paper_record_unavailable"};
    const std::unique_ptr<CRxDbPaperTableRecord, Close> page(record);
    // getPaperSize reports the last loaded database's dimensions, even for another active page.
    double scale = 0;
    page->getPaperScale(scale);
    if (!std::isfinite(scale) || scale <= 0) throw QueryError{"invalid_sheet_scale"};
    std::ostringstream out;
    out.imbue(std::locale::classic());
    out << std::setprecision(17) << "\"state\":\"sheet_read\",\"document_path\":" << quote(filename)
        << ",\"space_name\":" << quote(name.c_str()) << ",\"paper_count\":" << papers->getPaperCount()
        << ",\"paper_scale\":" << scale << ",\"title\":";
    field_list(out, *page, true);
    out << ",\"frame\":"; field_list(out, *page, false);
    out << ",\"bom\":"; bom_table(out, *page);
    out << ",\"callouts\":"; callouts(out, *space);
    if (design) design_snapshot(out, *db, *space);
    check_size(out);
    if (!(db->currentSpaceId() == id)) throw QueryError{"active_sheet_changed"};
    return out.str();
}
}

std::string read_sheet(const std::wstring& path) {
    try {
        auto manager = crxDocManager;
        if (!manager || !manager->isApplicationContext()) throw QueryError{"application_context_unavailable"};
        auto document = manager->mdiActiveDocument();
        auto matches = [&]() {
            return document && manager->mdiActiveDocument() == document && document->fileName() &&
                CompareStringOrdinal(document->fileName(), -1, path.c_str(), -1, TRUE) == CSTR_EQUAL;
        };
        if (!matches()) throw QueryError{"different_or_unsaved_document"};
        auto db = document->database();
        if (!db) throw QueryError{"drawing_database_unavailable"};
        auto data = sheet_snapshot(db, document->fileName());
        if (!matches()) throw QueryError{"active_sheet_changed"};
        return data + ",\"open_document_count\":" + std::to_string(manager->documentCount());
    } catch (const QueryError& error) {
        return std::string("\"state\":\"failed\",\"reason\":\"") + error.reason + '"';
    } catch (...) {
        return "\"state\":\"failed\",\"reason\":\"sheet_host_exception\"";
    }
}

namespace {
struct Change { bool title, clear; std::wstring key, value; };

void apply_fields(CRxDbPaperTableRecord& page, bool title, const std::vector<Change>& changes) {
    bool needed = false;
    for (const auto& c : changes) if (c.title == title) needed = true;
    if (!needed) return;
    CRxAttCollInfoObject* raw = nullptr;
    if (title) page.getTitleInfo(&raw); else page.getFrameInfo(&raw);
    if (!raw) throw QueryError{"missing_attributes"};
    auto release = [&](CRxAttCollInfoObject* p) { page.ReleaseAttCollInfoObject(p); };
    std::unique_ptr<CRxAttCollInfoObject, decltype(release)> fields(raw, release);
    int count = fields->getAttributesCount();
    if (count <= 0 || count > 512) throw QueryError{"invalid_field_count"};
    for (const auto& c : changes) {
        if (c.title != title) continue;
        int at = -1;
        for (int i = 0; i < count; ++i) {
            CxCHAR* name = nullptr;
            fields->getAttributeName(name, i);
            if (name && c.key == name) {
                if (at != -1) throw QueryError{"ambiguous_field"};
                at = i;
            }
        }
        if (at == -1) throw QueryError{"unknown_field"};
        if (c.clear) {
            CxCHAR* old = nullptr;
            fields->getAttributeValue(old, c.key.c_str());
            if (!old || c.value != old) throw QueryError{"field_old_value_mismatch"};
        }
        fields->setAttributeValue(c.clear ? L"" : c.value.c_str(), at);
    }
    check(title ? page.setTitleInfo(fields.get()) : page.setFrameInfo(fields.get()), "set_sheet_fields");
}

void apply_bom(CRxDbDatabase& db, CRxDbPaperTableRecord& page, std::wistringstream& input) {
    const auto table = open_bom(page);
    if (!table || !table->getRowCount()) throw QueryError{"missing_bom"};
    const int rows = table->getRowCount(), cols = table->getColCount();
    // Refuse tables whose displayed rows cannot be matched to the underlying data.
    {
        const auto id = GetCrxDbDataTable(&db);
        if (id.isNull()) throw QueryError{"bom_data_unavailable"};
        CRxDbDataTable* raw = nullptr;
        check(crxdbOpenObject(raw, id, CRxDb::kForRead), "open_bom_data");
        const std::unique_ptr<CRxDbDataTable, Close> data(raw);
        const auto count = static_cast<SIZE_T>(rows);
        if (!data || data->GetItemCount() != count || data->GetVisualItemCount() != count ||
            data->GetFillinItemCount() != count) throw QueryError{"hidden_or_merged_bom_rows"};
    }
    auto column = [&](const std::wstring& header) {
        int found = -1;
        for (int c = 0; c < cols; ++c) {
            CxCHAR* text = nullptr;
            table->getBomHeaderAt(c, text);
            if (!text || header != text) continue;
            if (found != -1) throw QueryError{"ambiguous_bom_column"};
            found = c;
        }
        if (found < 0) throw QueryError{"unknown_bom_column"};
        return found;
    };
    std::set<std::pair<int, int>> seen;
    std::wstring line;
    while (std::getline(input, line)) {
        const bool clear = line.compare(0, 2, L"C\t") == 0;
        std::wistringstream fields(clear ? line.substr(2) : line);
        std::wstring ordinal, serialHeader, serial, header, oldValue, value;
        if (!std::getline(fields, ordinal, L'\t') || !std::getline(fields, serialHeader, L'\t') ||
            !std::getline(fields, serial, L'\t') || !std::getline(fields, header, L'\t') ||
            !std::getline(fields, oldValue, L'\t') || serial.empty() || header.empty() || serialHeader.empty() ||
            seen.size() >= 16) throw QueryError{"invalid_bom_change"};
        if (clear) {
            // The explicit clear form ends at the nonempty expected old text, never a missing new value.
            if (oldValue.empty() || !fields.eof()) throw QueryError{"invalid_bom_clear"};
        } else if (!std::getline(fields, value) || value.empty() || value.find(L'\t') != std::wstring::npos) {
            throw QueryError{"invalid_bom_change"};
        }
        const int key = column(serialHeader), col = column(header);
        int row = -1;
        for (int r = 0; r < rows; ++r) {
            CxCHAR* text = nullptr;
            table->getBomItemAt(r, key, text);
            if (!text || serial != text) continue;
            if (row != -1) throw QueryError{"ambiguous_bom_serial"};
            row = r;
        }
        if (key == col || row < 0 || ordinal != std::to_wstring(row + 1) || !seen.emplace(row, col).second)
            throw QueryError{"invalid_bom_target"};
        CxCHAR* old = nullptr;
        table->getBomItemAt(row, col, old);
        if (!old || oldValue != old) throw QueryError{"bom_old_value_mismatch"};
        table->setBomItemAt(row, col, value.c_str());
    }
    if (seen.empty()) throw QueryError{"empty_change"};
    check(page.setBomInfo(table.get()), "set_bom_info");
}

void fill_page(CRxDbDatabase& db, const std::wstring& payload, const std::string& op, const std::wstring& dir) {
    std::wistringstream input(payload);
    std::wstring name, line;
    if (!std::getline(input, name) || name.empty()) throw QueryError{"missing_paper"};
    CRxDbPaperTable* raw = nullptr;
    check(db.getPaperTable(raw, CRxDb::kForRead), "open_fill_table");
    if (!raw) throw QueryError{"paper_table_unavailable"};
    const std::unique_ptr<CRxDbPaperTable, Close> papers(raw);
    if (papers->getPaperCount() != 1) throw QueryError{"fill_requires_single_paper"};
    CRxDbObjectId id;
    check(papers->getAt(name.c_str(), id), "lookup_fill_paper");
    if (id.isNull() || !(id == papers->CurrentPaperId())) throw QueryError{"drawing_space_mismatch"};
    CRxDbPaperTableRecord* record = nullptr;
    check(papers->getAt(name.c_str(), record, (op == "replace_frame_copy" || op == "replace_title_copy") ? CRxDb::kForWrite : CRxDb::kForRead), "open_fill_paper");
    if (!record) throw QueryError{"paper_record_unavailable"};
    const std::unique_ptr<CRxDbPaperTableRecord, Close> page(record);
    if (op == "edit_bom_copy") return apply_bom(db, *page, input);
    if (op == "resize_circles_copy") return resize_circles(db, input);
    if (op == "audit_links_copy" && name == payload) return;
    if (op == "edit_rows_copy") { edit_rows(db, *page, input); return refresh_bom(*page); }
    if (op == "edit_text_copy") return direct_texts(db,nullptr,&input);
    if (op == "transform_copy") return transform_profile(db,input);
    if (op == "replace_title_copy") {
        const auto path = dir + L"\\template.chd";
        const auto attrs = GetFileAttributesW(path.c_str());
        if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT |
            FILE_ATTRIBUTE_DEVICE)) || name != payload) throw QueryError{"invalid_title_input"};
        check(page->setTitleByFile(path.c_str()),"set_title_by_file");
        return;
    }
    if (op == "replace_frame_copy") {
        const auto path = dir + L"\\template.cfm";
        const auto attrs = GetFileAttributesW(path.c_str());
        if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT |
            FILE_ATTRIBUTE_DEVICE)) || name != payload) throw QueryError{"invalid_frame_input"};
        check(page->setFrameByFile(path.c_str()), "set_frame_by_file");
        return;
    }
    if (op != "fill_copy") throw QueryError{"unsupported_copy_operation"};
    std::vector<Change> changes;
    std::set<std::wstring> keys;
    while (std::getline(input, line)) {
        // CT/CF carry the expected old text. A truncated T/F assignment must never clear a field.
        const bool clear = !line.empty() && line[0] == L'C';
        if (clear) line.erase(0, 1);
        const auto split = line.find(L'\t', 2);
        if (line.size() < 5 || line[1] != L'\t' || (line[0] != L'T' && line[0] != L'F') ||
            split == std::wstring::npos || split <= 2 || split+1 == line.size() ||
            line.find(L'\t', split+1) != std::wstring::npos || changes.size() >= 16 ||
            !keys.insert(line.substr(0,split)).second) throw QueryError{"invalid_field_change"};
        changes.push_back({line[0] == L'T', clear, line.substr(2,split-2), line.substr(split+1)});
    }
    if (changes.empty()) throw QueryError{"empty_change"};
    apply_fields(*page, true, changes);
    apply_fields(*page, false, changes);
}
}

// The client stages bytes under the request UUID. CRX cannot choose a user output path,
// mutate the active document, or overwrite the source. Only the client can publish a new file.
#include "plot.inc"

UINT_PTR plot_owner() { return reinterpret_cast<UINT_PTR>(plot::owner.load()); }
UINT_PTR plot_child() { return reinterpret_cast<UINT_PTR>(plot::pickerChild.load()); }

std::string advance_plot() {
    auto& job = plot::current;
    if (!job) return {};
    std::string result;
    try { result = job->tick(); }
    catch (...) {
        job->error = "print_host_exception";
        if (!job->sending) result = job->finish(false);
    }
    if (!result.empty()) { plot::owner = nullptr; job.reset(); }
    return result;
}

CRxDb::CRxDbExbVersion parse_exb_version(const std::wstring& payload, std::string& label) {
    std::wistringstream input(payload);
    std::wstring tag, value, extra;
    if (!std::getline(input, tag, L'\t') || tag != L"VERSION" || !std::getline(input, value) ||
        value.empty() || std::getline(input, extra))
        throw QueryError{"invalid_exb_version_payload"};
    if (value == L"2011") { label = "2011"; return CRxDb::kEXB_VER_2011; }
    if (value == L"2013") { label = "2013"; return CRxDb::kEXB_VER_2013; }
    if (value == L"2015") { label = "2015"; return CRxDb::kEXB_VER_2015; }
    if (value == L"2018") { label = "2018"; return CRxDb::kEXB_VER_2018; }
    if (value == L"2022") { label = "2022"; return CRxDb::kEXB_VER_2022; }
    if (value == L"2024") { label = "2024"; return CRxDb::kEXB_VER_2024; }
    throw QueryError{"unsupported_exb_version"};
}

std::string sheet_copy(HWND dispatcher, const std::string& key, const std::wstring& changes, const std::string& op) {
    const bool design = op == "inspect_title_copy" || op == "replace_title_copy" || op == "inspect_text_copy" || op == "edit_text_copy" ||
                        op == "transform_copy" || op == "inspect_design_copy" || op == "resize_circles_copy" || op == "replace_frame_copy" || op == "edit_rows_copy";
    const bool printing = op == "plot_pdf_copy";
    bool openingForPrint = false;
    try {
        auto manager = crxDocManager;
        if (!manager || !manager->isApplicationContext()) throw QueryError{"application_context_unavailable"};
        wchar_t temp[MAX_PATH+1] = {};
        const auto n = GetTempPathW(MAX_PATH, temp);
        if (!n || n >= MAX_PATH) throw QueryError{"temporary_path_unavailable"};
        auto dir = std::wstring(temp) + L"caxa-sheet-" + std::wstring(key.begin(), key.end());
        const auto stem = printing ? L"plot-" + std::wstring(key.begin(), key.end()) : std::wstring(L"input");
        const auto path = dir + L"\\" + stem + L".exb", output = dir + L"\\saved", dest = output + L"\\result.exb";
        std::wstring paper;
        bool landscape = false;
        CRxDb::CRxDbExbVersion conversionVersion = CRxDb::kEXB_CURRENT;
        std::string conversionLabel, beforeConversion;
        const auto flags = GetFileAttributesW(dir.c_str()), attrs = GetFileAttributesW(path.c_str());
        if (flags == INVALID_FILE_ATTRIBUTES || !(flags & FILE_ATTRIBUTE_DIRECTORY) ||
            (flags & FILE_ATTRIBUTE_REPARSE_POINT) || attrs == INVALID_FILE_ATTRIBUTES ||
            (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DEVICE)))
            throw QueryError{"staged_copy_unavailable"};
        auto active = manager->mdiActiveDocument();
        std::string data;
        const bool drawing = op == "draw_copy";
        const bool blank = drawing && changes.compare(0, 4, L"NEW\n") == 0;
        int prior = 0, added = 0;
        {
            CRxDbDatabase db(blank, !blank);
            if (!blank) check(db.readDwgFile(path.c_str()), "read_staged_exb");
            if (op == "inspect_pages_copy") data = page_inventory(db,path.c_str());
            else if (printing || op == "inspect_paper_copy") data = paper_snapshot(db, path.c_str(), paper, landscape);
            else if (op == "inspect_profile_copy") {
                data = sheet_snapshot(&db, path.c_str(), true);
                std::ostringstream out;
                out.imbue(std::locale::classic());
                out << std::setprecision(17) << data << ",\"drawn\":[";
                drawing_rows(db, 0, &out, true);
                out << ']';
                check_size(out);
                data = out.str();
            } else if (changes.empty()) data = extra_snapshot(db,op,sheet_snapshot(&db, path.c_str(), design));
            else {
                if (drawing) {
                    prior = drawing_rows(db, 0, nullptr);
                    added = draw_primitives(db, changes, blank);
                } else if (op == "convert_version_copy") {
                    conversionVersion = parse_exb_version(changes, conversionLabel);
                    beforeConversion = page_inventory(db, path.c_str());
                } else fill_page(db, changes, op, dir);
                if (!CreateDirectoryW(output.c_str(), nullptr)) throw QueryError{"cannot_reserve_result"};
                const auto saveVersion = op == "audit_links_copy" ? CRxDb::kEXB_VER_2007 :
                    (op == "convert_version_copy" ? conversionVersion : CRxDb::kEXB_CURRENT);
                check(db.saveAs(dest.c_str(), false, saveVersion), "save_new_exb");
            }
        }
        if (printing) {
            if (manager->mdiActiveDocument() != active) throw QueryError{"active_document_changed"};
            if (!CreateDirectoryW(output.c_str(), nullptr)) throw QueryError{"cannot_reserve_result"};
            openingForPrint = true;
            return plot::begin(dispatcher, path, output + L"\\result.pdf", paper, landscape, data);
        }
        if (!changes.empty()) {
            CRxDbDatabase reopened(false, true);
            check(reopened.readDwgFile(dest.c_str()), "reopen_new_exb");
            data = extra_snapshot(reopened,op,sheet_snapshot(&reopened, dest.c_str(), design || drawing));
            if (op == "convert_version_copy") {
                if (page_inventory(reopened, path.c_str()) != beforeConversion)
                    throw QueryError{"conversion_page_inventory_changed"};
                data += ",\"conversion_page_inventory_verified\":true";
                data += ",\"conversion_target\":\"" + conversionLabel +
                    "\",\"conversion_api\":\"CRxDbDatabase.saveAs(CRxDbExbVersion)\"";
            }
            if (drawing) {
                std::ostringstream out;
                out.imbue(std::locale::classic());
                out << std::setprecision(17) << data << ",\"prior_count\":" << prior << ",\"drawn\":[";
                if (drawing_rows(reopened, prior, &out) != prior + added) throw QueryError{"wrong_drawing_count"};
                out << ']';
                check_size(out);
                data = out.str();
            }
        }
        if (manager->mdiActiveDocument() != active) throw QueryError{"active_document_changed"};
        return data;
    } catch (const QueryError& error) {
        return std::string("\"state\":\"failed\",\"reason\":\"") + error.reason + '"' +
            (printing && !openingForPrint ? ",\"submitted\":false" : "");
    } catch (...) {
        return std::string("\"state\":\"failed\",\"reason\":\"copy_host_exception\"") +
            (printing && !openingForPrint ? ",\"submitted\":false" : "");
    }
}
