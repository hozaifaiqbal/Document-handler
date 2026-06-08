from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import streamlit as st

import database as db
from config import PUBLIC_BASE_URL, make_access_url
from pdf_service import generate_share_pdf
from security import decrypt_file, encrypt_uploaded_file


DOCUMENT_CATEGORIES = [
    "Identity",
    "Address",
    "Education",
    "Employment",
    "Financial",
    "Travel",
    "Other",
]

SENSITIVITY_LEVELS = ["High", "Medium", "Low"]
ACCESS_MODES = ["View only", "Download allowed", "Manual approval required"]


def page_setup() -> None:
    st.set_page_config(
        page_title="Private Document Handler",
        layout="wide",
    )
    db.init_db()


def access_portal_view(token: str) -> None:
    st.title("Secure Document Access")
    details = db.get_access_token_details(token)
    if details is None:
        st.error("This access link is invalid.")
        return

    expires_on = date.fromisoformat(details["expires_on"])
    session_key = f"token_claimed_{token}"
    already_claimed_here = bool(st.session_state.get(session_key))
    is_expired = date.today() > expires_on
    is_revoked = details["status"] != "ACTIVE" or details["share_status"] != "ACTIVE"
    is_used_up = (
        int(details["access_count"]) >= int(details["max_accesses"])
        and not already_claimed_here
    )

    if is_revoked:
        st.error("This access link has been revoked.")
        return
    if is_expired:
        st.error("This access link has expired.")
        return
    if is_used_up:
        st.error("This access link has already been used.")
        return

    display_access_count = int(details["access_count"])
    if not already_claimed_here:
        db.record_token_access(token)
        st.session_state[session_key] = True
        display_access_count += 1

    st.success("Access approved.")
    st.write(f"**Document:** {details['name']}")
    st.write(f"**Recipient:** {details['recipient']}")
    st.write(f"**Purpose:** {details['purpose']}")
    st.write(f"**Valid until:** {details['expires_on']}")
    st.write(
        f"**Access limit:** {display_access_count} of {details['max_accesses']} used"
    )

    if details["storage_type"] == "encrypted_file":
        try:
            data = decrypt_file(details["encrypted_path"])
        except Exception:
            st.error("The encrypted file could not be opened. Check the master key.")
            return
        st.download_button(
            "Download document",
            data=data,
            file_name=details["original_filename"] or f"{details['name']}.bin",
            key=f"recipient_download_{token}",
        )
    elif details["external_url"]:
        st.warning("This document record points to an external link.")
        st.link_button("Open document link", details["external_url"])
    else:
        st.error("This document has no accessible file attached.")


def add_document_view() -> None:
    st.subheader("Add a Document")
    source_type = st.radio(
        "Document source",
        ["Encrypted local upload", "Existing secure link"],
        horizontal=True,
    )

    with st.form("add_document_form", clear_on_submit=True):
        name = st.text_input("Document name", placeholder="PAN Card")
        category = st.selectbox("Category", DOCUMENT_CATEGORIES)
        sensitivity = st.selectbox("Sensitivity", SENSITIVITY_LEVELS)
        notes = st.text_area("Private notes", placeholder="Optional internal note")

        uploaded_file = None
        external_url = None
        if source_type == "Encrypted local upload":
            uploaded_file = st.file_uploader(
                "Upload file to encrypted local vault",
                type=["pdf", "png", "jpg", "jpeg", "doc", "docx"],
            )
        else:
            external_url = st.text_input(
                "Secure link",
                placeholder="Paste a restricted Google Drive or cloud link",
            )

        submitted = st.form_submit_button("Save document")

    if submitted:
        if not name.strip():
            st.error("Please enter a document name.")
            return
        if source_type == "Encrypted local upload" and uploaded_file is None:
            st.error("Please upload a file.")
            return
        if source_type == "Existing secure link" and not external_url:
            st.error("Please add a secure link.")
            return

        encrypted_path = None
        checksum = None
        original_filename = None
        storage_type = "external_link"

        if uploaded_file is not None:
            original_filename = uploaded_file.name
            encrypted_path, checksum = encrypt_uploaded_file(
                uploaded_file.name,
                uploaded_file.getvalue(),
            )
            storage_type = "encrypted_file"

        db.add_document(
            name=name.strip(),
            category=category,
            sensitivity=sensitivity,
            storage_type=storage_type,
            original_filename=original_filename,
            encrypted_path=encrypted_path,
            external_url=external_url,
            checksum=checksum,
            notes=notes,
        )
        st.success("Document saved privately.")


def library_view() -> None:
    st.subheader("Document Library")
    docs = db.list_documents()
    if not docs:
        st.info("No documents added yet.")
        return

    for doc in docs:
        with st.expander(f"{doc['name']} - {doc['category']}"):
            col1, col2, col3 = st.columns(3)
            col1.write(f"**Sensitivity:** {doc['sensitivity']}")
            col2.write(f"**Storage:** {doc['storage_type'].replace('_', ' ')}")
            col3.write(f"**Added:** {doc['created_at']}")
            if doc["original_filename"]:
                st.write(f"**Original file:** {doc['original_filename']}")
            if doc["external_url"]:
                st.write(f"**Secure link:** {doc['external_url']}")
            if doc["notes"]:
                st.write(f"**Notes:** {doc['notes']}")
            if doc["storage_type"] == "encrypted_file":
                try:
                    data = decrypt_file(doc["encrypted_path"])
                    st.download_button(
                        "Download decrypted copy",
                        data=data,
                        file_name=doc["original_filename"] or f"{doc['name']}.bin",
                        key=f"download_{doc['id']}",
                    )
                except Exception:
                    st.warning("Could not decrypt this file. Check the master key.")


def share_builder_view() -> None:
    st.subheader("Create a Sharing PDF")
    st.caption(f"Temporary links will use this base address: {PUBLIC_BASE_URL}")
    docs = db.list_documents()
    if not docs:
        st.info("Add documents first, then generate sharing PDFs.")
        return

    with st.form("share_form"):
        col1, col2 = st.columns(2)
        recipient = col1.text_input("Recipient", placeholder="ABC Company / HR team")
        purpose = col2.text_input("Purpose", placeholder="Employment verification")
        expires_on = col1.date_input(
            "Valid until",
            value=date.today() + timedelta(days=7),
            min_value=date.today(),
        )
        access_mode = col2.selectbox("Access mode", ACCESS_MODES)
        max_accesses = col1.number_input(
            "Allowed opens per document link",
            min_value=1,
            max_value=25,
            value=1,
            step=1,
        )
        watermark = st.text_input(
            "Watermark / confidentiality text",
            placeholder="Shared only with ABC Company for employment verification",
        )

        st.markdown("**Select documents**")
        selected_ids: list[int] = []
        for doc in docs:
            label = f"{doc['name']} ({doc['category']}, {doc['sensitivity']})"
            if st.checkbox(label, key=f"doc_{doc['id']}"):
                selected_ids.append(int(doc["id"]))

        submitted = st.form_submit_button("Generate PDF")

    if submitted:
        if not recipient.strip() or not purpose.strip():
            st.error("Recipient and purpose are required.")
            return
        if not selected_ids:
            st.error("Select at least one document.")
            return

        selected_docs = db.get_documents_by_ids(selected_ids)
        share_id = db.create_share(
            recipient=recipient.strip(),
            purpose=purpose.strip(),
            expires_on=expires_on.isoformat(),
            access_mode=access_mode,
            watermark=watermark.strip(),
            document_ids=selected_ids,
        )
        token_by_doc_id = db.create_access_tokens(
            share_id=share_id,
            document_ids=selected_ids,
            expires_on=expires_on.isoformat(),
            max_accesses=int(max_accesses),
        )
        pdf_documents = []
        for doc in selected_docs:
            item = dict(doc)
            item["access_url"] = make_access_url(token_by_doc_id[int(doc["id"])])
            pdf_documents.append(item)

        pdf_path = generate_share_pdf(
            share_id=share_id,
            recipient=recipient.strip(),
            purpose=purpose.strip(),
            expires_on=expires_on.strftime("%d %b %Y"),
            access_mode=f"{access_mode}, {int(max_accesses)} allowed open(s)",
            watermark=watermark.strip(),
            documents=pdf_documents,
        )
        db.update_share_pdf_path(share_id, pdf_path)
        st.success("Sharing PDF generated.")
        with Path(pdf_path).open("rb") as pdf_file:
            st.download_button(
                "Download generated PDF",
                data=pdf_file.read(),
                file_name=Path(pdf_path).name,
                mime="application/pdf",
            )


def audit_view() -> None:
    st.subheader("Sharing Audit")
    shares = db.list_shares()
    if not shares:
        st.info("No sharing PDFs generated yet.")
        return

    for share in shares:
        with st.expander(
            f"#{share['id']} - {share['recipient']} - {share['status']}"
        ):
            col1, col2, col3 = st.columns(3)
            col1.write(f"**Purpose:** {share['purpose']}")
            col2.write(f"**Expires:** {share['expires_on']}")
            col3.write(f"**Documents:** {share['document_count']}")
            st.write(f"**Created:** {share['created_at']}")
            if share["pdf_path"]:
                st.write(f"**PDF:** {share['pdf_path']}")
            tokens = db.list_tokens_for_share(int(share["id"]))
            if tokens:
                st.markdown("**Document links**")
                for token in tokens:
                    token_status = token["status"]
                    used = f"{token['access_count']}/{token['max_accesses']}"
                    st.write(
                        f"{token['name']} - {token_status} - used {used} - expires {token['expires_on']}"
                    )
                    if token_status == "ACTIVE":
                        if st.button(
                            f"Revoke {token['name']}",
                            key=f"revoke_token_{token['token']}",
                        ):
                            db.revoke_token(token["token"])
                            st.rerun()
            if share["status"] == "ACTIVE":
                if st.button("Mark as revoked", key=f"revoke_{share['id']}"):
                    db.revoke_share(int(share["id"]))
                    st.rerun()


def privacy_notes_view() -> None:
    st.subheader("Privacy Rules Built Into This Version")
    st.markdown(
        """
        - Uploaded originals are encrypted before being stored in the local vault.
        - Generated PDFs only include the documents selected for that recipient.
        - Each selected document gets a temporary app-generated access link.
        - Each access link has an expiry date and a limited number of allowed opens.
        - The master document library is never exported as one public file.
        - Every generated PDF is recorded in the audit log.
        - Revoking a share disables every document link inside that sharing PDF.
        """
    )


def main() -> None:
    page_setup()
    token = st.query_params.get("token")
    if token:
        access_portal_view(str(token))
        return

    st.title("Private Document Handler")
    st.caption("Create purpose-specific document sharing PDFs without exposing your whole library.")

    tab_add, tab_library, tab_share, tab_audit, tab_privacy = st.tabs(
        ["Add", "Library", "Create PDF", "Audit", "Privacy"]
    )
    with tab_add:
        add_document_view()
    with tab_library:
        library_view()
    with tab_share:
        share_builder_view()
    with tab_audit:
        audit_view()
    with tab_privacy:
        privacy_notes_view()


if __name__ == "__main__":
    main()
