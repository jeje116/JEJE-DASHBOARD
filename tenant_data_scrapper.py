import asyncio
import os
import pandas as pd
from playwright.async_api import async_playwright
from datetime import datetime
import getpass

# Configuration
BASE_URL = "https://cathalia-residence-production.up.railway.app"
LOGIN_URL = f"{BASE_URL}/login"
OUTPUT_DIR = "output_data"

if not os.path.exists(OUTPUT_DIR):
    os.makedirs(OUTPUT_DIR)

class CathaliaScraper:
    def __init__(self):
        self.browser = None
        self.context = None
        self.page = None
        self.data = {}

    async def start(self):
        """Initialize the browser."""
        self.playwright = await async_playwright().start()
        # Launch browser (headless=False so you can see it working/debugging)
        self.browser = await self.playwright.chromium.launch(headless=False)
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()

    async def login(self, email, password):
        """Log in to the dashboard."""
        print(f"Navigating to {LOGIN_URL}...")
        await self.page.goto(LOGIN_URL)
        
        # Wait for email input to be available
        print("Entering credentials...")
        await self.page.fill('input[type="email"]', email)
        await self.page.fill('input[type="password"]', password)
        
        # Submit form
        await self.page.click('button[type="submit"]')
        
        # Wait for success
        try:
            await self.page.wait_for_selector('text=Dashboard', timeout=10000)
            print("Login successful!")
        except:
            print("Warning: Dashboard text not found. Checking for Sidebar...")
            await self.page.wait_for_selector('text=Tenant', timeout=10000)
            print("Login successful (found Sidebar).")

    async def scrape_all_pages_table(self, page_name, table_selector='table'):
        """Scrape all pages of a table by clicking generic 'Next' button."""
        print(f"Scraping {page_name} data (all pages)...")
        all_rows = []
        headers = []
        page_num = 1
        
        while True:
            print(f"  Processing page {page_num}...")
            
            # Wait for table
            try:
                await self.page.wait_for_selector(table_selector, timeout=5000)
            except:
                print(f"  No table found on page {page_num}. Ending.")
                break

            # Get Headers (on first page only)
            if page_num == 1:
                # Use query_selector to ensure we target the right table for headers
                # We need to use the selector logic. 
                # Note: eval_on_selector_all with nested selector works only if CSS is valid.
                # Playwright's :has-text is not valid CSS for browser eval strictly, but Playwright engine handles it?
                # Actually, eval_on_selector_all passes the selector to the engine. Playwright engine supports custom pseudo-classes.
                # But let's be careful. If eval fails, we might just query.
                try:
                    headers = await self.page.eval_on_selector_all(f'{table_selector} >> thead th', 'elements => elements.map(e => e.innerText.trim())')
                except Exception as e:
                    # Fallback or empty if selector issue
                    print(f"  Warning: Could not extract headers: {e}")
                    headers = []

            # Get Rows and Link Details
            # We use >> to chain selectors safely in Playwright
            try:
                page_data = await self.page.eval_on_selector_all(f'{table_selector} >> tbody tr', '''elements => elements.map(e => {
                    const cells = Array.from(e.querySelectorAll('td'));
                    const rowData = cells.map(cell => cell.innerText.trim());
                    
                    const candidates = Array.from(e.querySelectorAll('a, button'));
                    const detailEl = candidates.find(el => {
                        const txt = el.innerText.toLowerCase();
                        const href = el.getAttribute('href') || "";
                        return txt.includes('detail') || href.includes('detail') || href.includes('booking');
                    });

                    let href = "";
                    if (detailEl) {
                        href = detailEl.getAttribute('href');
                        if (!href && detailEl.tagName === 'BUTTON') {
                            href = ""; 
                        }
                    }
                    return { data: rowData, href: href };
                })''')
            except Exception as e:
                print(f"  Error extracting rows: {e}")
                break
            
            if not page_data:
                break
                
            for item in page_data:
                row_dict = {}
                for i, cell_val in enumerate(item['data']):
                    if i < len(headers):
                        row_dict[headers[i]] = cell_val
                    else:
                        row_dict[f"col_{i}"] = cell_val
                
                row_dict['Detail_Link'] = item['href']
                all_rows.append(row_dict)

            # Check for Next Button
            # We restrict Next button search to the vicinity or global?
            # Standard pagination.
            next_btn = await self.page.query_selector('button:has-text(">"), a:has-text(">"), [aria-label="Next"], .pagination-next')
            
            if next_btn and await next_btn.is_visible() and await next_btn.is_enabled():
                # Avoid clicking next on first table if we are scraping table 1?
                # If page_name implies Table 1 and we see Table 2's pagination?
                # For safety: If we scraped rows and 'Daftar Kamar' is separate, we assume global pagination applies to the main list (Table 2).
                # Table 1 typically handles fewer items.
                if "Table 1" in page_name:
                    print("  Skipping pagination for Table 1.")
                    break
                    
                await next_btn.click()
                await self.page.wait_for_timeout(1000) 
                page_num += 1
            else:
                break
        
        print(f"Finished scraping {page_name}. Total rows: {len(all_rows)}")
        
        return pd.DataFrame(all_rows)

    async def scrape_detail_page(self, url, rules):
        """Generic helper to scrape key-value pairs from a detail page based on label rules."""
        print(f"  Scraping detail: {url}")
        info = {}
        try:
            await self.page.goto(url)
            # Generic wait for body or a specific common element
            await self.page.wait_for_selector('body', timeout=5000)
            
            for label in rules:
                try:
                    # Strategy: Find element with text=label, grab valid next sibling/parent-sibling
                    # We try multiple selectors to be robust against layout variations (grid vs list)
                    
                    # 1. Label is a dt/div, value is next dd/div
                    # 2. Label is inside a container, value is next container
                    
                    # This JS eval tries to find the text node/element and return the "next logical text"
                    val = await self.page.eval_on_selector(f'text={label}', '''e => {
                        // 1. Next Sibling commonly
                        if (e.nextElementSibling && e.nextElementSibling.innerText.trim()) return e.nextElementSibling.innerText;
                        
                        // 2. Parent's Next Sibling (Grid columns often: <div>Label</div><div>Value</div>)
                        if (e.parentElement.nextElementSibling && e.parentElement.nextElementSibling.innerText.trim()) return e.parentElement.nextElementSibling.innerText;
                        
                        // 3. Definition Lists dl > dt > dd
                        // If e is dt, next is dd
                        
                        return "";
                    }''')
                    info[label] = val.strip() if val else ""
                except:
                    # Specific Fallbacks for complex structures if needed
                    info[label] = ""
                    
        except Exception as e:
            print(f"    Error loading/scraping {url}: {e}")
            
        return info

    def restructure_data(self, df, column_map, desired_order):
        """Helper to rename and reorder columns, filling missing ones."""
        # Standardize matching: Rename existing cols based on map
        # We start with a copy to avoid SettingWithCopy warnings
        df = df.copy()
        
        # Simple fuzzy matching or exact matching?
        # Let's try exact matching from the provided map keys
        # But first, handle case validation if possible. 
        # For now, we assume the scraper produces consistent headers like "Kamar", "Nama", etc.
        
        # Rename columns
        # Swap keys/values for pd.rename (it wants {old: new})
        # My map input logic: {Target: Source} or {Source: Target}?
        # Let's assume input column_map is {OldName: NewName}
        df.rename(columns=column_map, inplace=True)
        
        # Ensure target columns exist
        for col in desired_order:
            if col not in df.columns:
                df[col] = "" # Fill missing with empty string
        
        # Return reindexed
        return df[desired_order]

    async def scrape_tenants(self):
        print("Navigating to Tenant page...")
        await self.page.click('text=Tenant') 
        await self.page.wait_for_timeout(2000)
        
        df = await self.scrape_all_pages_table("Tenant")
        if not df.empty:
            # Generate ID Tenant
            df.insert(0, 'id_tenant', [f"T-{i+1:03d}" for i in range(len(df))])
            
            # Deep Scrape
            print("Starting deep scraping for Tenant Details...")
            detail_records = []
            labels = ['Nomor Telepon', 'Pekerjaan', 'Status Pernikahan', 'Nama Instansi', 'Nomor Telepon Instansi', 'Nama Kontak Darurat', 'Hubungan', 'Nomor Telepon Darurat', 'Bank', 'Nomor Rekening', 'Atas Nama']
            
            if 'Detail_Link' in df.columns:
                for index, row in df.iterrows():
                    href = row['Detail_Link']
                    if href:
                        full_url = href if href.startswith('http') else f"{BASE_URL}{href}"
                        info = await self.scrape_detail_page(full_url, labels)
                        detail_records.append(info)
                    else:
                        detail_records.append({})
                        
                df.drop(columns=['Detail_Link'], inplace=True)
            
            if detail_records:
                detail_df = pd.DataFrame(detail_records)
                df = pd.concat([df.reset_index(drop=True), detail_df.reset_index(drop=True)], axis=1)

            # Restructure
            # Desired: Cabang, id_tenant, Nama, Email, Tipe, No Kamar, Tipe Kamar, Check-in, Sewa/Bulan
            # Headers usually: Nama, Email, Tipe, Kamar, Cabang, Check-in, Sewa/Bulan, Aksi
            col_map = {
                'Kamar': 'No Kamar'
                # distinct match needed
            }
            target_cols = ['Cabang', 'id_tenant', 'Nama', 'Email', 'Tipe', 'No Kamar', 'Tipe Kamar', 'Check-in', 'Sewa/Bulan']
            
            df = self.restructure_data(df, col_map, target_cols)
            
            self.data['Tenant'] = df
            print(f"Scraped {len(df)} tenants.")

    async def scrape_rooms(self):
        print("Navigating to Kamar page...")
        await self.page.click('text=Kamar')
        await self.page.wait_for_timeout(2000)
        await self.page.wait_for_load_state('networkidle')
        
        # Scrape Table 1: Checkout Terjadwal
        print("Scraping Table 1 (Checkout Terjadwal)...")
        # We use :has-text("Tenant") assuming it's in the header
        # Using try/except to avoid crashing if Table 1 doesn't exist (e.g. no scheduled checkouts)
        try:
             df1 = await self.scrape_all_pages_table("Kamar Table 1", table_selector='table:has-text("Tenant")')
        except Exception as e:
             print(f"Table 1 not found or empty: {e}")
             df1 = pd.DataFrame()
        
        # Scrape Table 2: Daftar Kamar
        # Selector: Look for table with "No. Kamar" (First column usually)
        print("Scraping Table 2 (Daftar Kamar)...")
        # We try strict text first. If distinct tables exist, this should work.
        # Fallback: table >> nth=1 if strict text fails?
        # Let's try the text selector first.
        try:
            df2 = await self.scrape_all_pages_table("Kamar Table 2", table_selector='table:has-text("No. Kamar")')
        except Exception as e:
            print(f"Table 2 text selector failed, trying valid nth-child: {e}")
            df2 = await self.scrape_all_pages_table("Kamar Table 2", table_selector='table >> nth=1')
        
        # Deep Scrape Table 2 only (User instruction: "masuklah ke lihat detail nya juga untuk tabel ke 2")
        if not df2.empty:
            print("Starting deep scraping for Room Details (Table 2)...")
            detail_records = []
            labels = ['Nomor Kamar', 'Harga Sewa', 'Cabang', 'Tipe Kamar', 'Kamar Mandi', 'Lemari Pakaian', 'Jendela Hadap Luar', 'AC', 'Kursi', 'Smart TV', 'Dibuat pada', 'Terakhir diperbarui']
            
            if 'Detail_Link' in df2.columns:
                for index, row in df2.iterrows():
                    href = row['Detail_Link']
                    if href:
                        full_url = href if href.startswith('http') else f"{BASE_URL}{href}"
                        info = await self.scrape_detail_page(full_url, labels)
                        detail_records.append(info)
                    else:
                        detail_records.append({})
            
                df2.drop(columns=['Detail_Link'], inplace=True)
            
            if detail_records:
                detail_df = pd.DataFrame(detail_records)
                df2 = pd.concat([df2.reset_index(drop=True), detail_df.reset_index(drop=True)], axis=1)

        # Merge Logic
        # Table 1 cols: Tenant, Kamar, Tipe, Tanggal Checkout
        # Table 2 cols: No. Kamar, Tipe, Kapasitas, Harga/Bulan, Fasilitas, Status, Checkout (maybe empty), + Details
        
        # We need to normalize df2 columns to match df1 for a clean concat
        print("Merging tables...")
        
        # Rename df2 columns to align with df1/target
        # Note: We use safe rename (ignore if missing)
        rename_map_2 = {
            'No. Kamar': 'Kamar', 
            'Checkout': 'Tanggal Checkout'
        }
        df2.rename(columns=rename_map_2, inplace=True)
        
        # Now both have 'Kamar', 'Tipe', 'Tanggal Checkout'
        # We concat.
        df_combined = pd.concat([df1, df2], ignore_index=True)
        
        # Restructure
        col_map = {
            # 'Kamar' is already correct
            # 'Tanggal Checkout' is already correct
            'Kapasitas': 'kapasitas',
            'Harga/Bulan': 'harga/bulan',
            'Fasilitas': 'fasilitas',
            'Status': 'status',
            'Dibuat pada': 'tanggal dibuat',
            'Terakhir diperbarui': 'tanggal diperbarui'
        }
        
        target_cols = ['Tipe', 'Kamar', 'id_tenant', 'Tenant', 'kapasitas', 'harga/bulan', 'fasilitas', 'status', 'Tanggal Checkout', 'tanggal dibuat', 'tanggal diperbarui']
        
        df = self.restructure_data(df_combined, col_map, target_cols)
        
        # Link Tenant Info (id_tenant, Tenant) 
        try:
            if 'Tenant' in self.data:
                tenant_df = self.data['Tenant']
                
                # Check for duplicate 'No Kamar' in tenant_df might be issue?
                # Assuming 'No Kamar' is unique enough
                if 'No Kamar' in tenant_df.columns:
                    room_to_id = dict(zip(tenant_df['No Kamar'], tenant_df['id_tenant']))
                    room_to_name = dict(zip(tenant_df['No Kamar'], tenant_df['Nama']))
                    
                    # Logic: If 'id_tenant' is empty/NaN, try lookup.
                    # We map 'Kamar' column.
                    # Verify df['Kamar'] is a Series (it should be now)
                    if isinstance(df['Kamar'], pd.DataFrame):
                         print("Warning: 'Kamar' column is duplicated! Fixing...")
                         # If duplicated, take the first one?
                         df['Kamar'] = df['Kamar'].iloc[:, 0]
                    
                    mapped_ids = df['Kamar'].map(room_to_id).fillna("")
                    mapped_names = df['Kamar'].map(room_to_name).fillna("")
                    
                    # Fill missing
                    # We use native loop or apply if replace/other methods fail?
                    # But replace+fillna is standard.
                    
                    if 'id_tenant' in df.columns:
                        df['id_tenant'] = df['id_tenant'].fillna("").replace("", pd.NA).fillna(mapped_ids)
                    if 'Tenant' in df.columns:
                        df['Tenant'] = df['Tenant'].fillna("").replace("", pd.NA).fillna(mapped_names)
        except Exception as e:
            print(f"Error linking Tenant info to Rooms: {e}")
            
        # Clean defaults
        df.fillna("", inplace=True)
        
        self.data['Kamar'] = df
        print(f"Scraped {len(df)} rooms (Combined Tables).")

    async def scrape_bookings(self):
        print("Navigating to Booking page...")
        await self.page.click('text=Booking')
        await self.page.wait_for_timeout(2000)
        
        df = await self.scrape_all_pages_table("Booking")
        
        if not df.empty:
            def split_booking_info(val):
                parts = str(val).split('\n')
                if len(parts) >= 2: return parts[0].strip(), parts[1].strip()
                return val, ""

            if df.shape[1] > 0:
                booking_split = df.iloc[:, 0].apply(split_booking_info)
                df.insert(0, 'Kode Booking Fixed', booking_split.apply(lambda x: x[0]))
                df.insert(1, 'Tanggal Booking', booking_split.apply(lambda x: x[1]))
            
            col_name_tenant = [c for c in df.columns if 'Tenant' in c]
            target_col = col_name_tenant[0] if col_name_tenant else df.columns[2]
            
            def split_tenant_info(val):
                parts = str(val).split('\n')
                if len(parts) >= 2: return parts[0].strip(), parts[1].strip()
                return val, ""
                
            tenant_split = df[target_col].apply(split_tenant_info)
            df.insert(3, 'Nama Tenant', tenant_split.apply(lambda x: x[0]))
            df.insert(4, 'Email Tenant', tenant_split.apply(lambda x: x[1]))
            
            # Clean raw
            cols_to_drop = []
            if 'Kode Booking' in df.columns: cols_to_drop.append('Kode Booking')
            elif 'Kode' in df.columns: cols_to_drop.append('Kode')
            if 'Tenant' in df.columns: cols_to_drop.append('Tenant')
            df.drop(columns=cols_to_drop, inplace=True, errors='ignore')

            # Link ID
            if 'Tenant' in self.data:
                tenant_df = self.data['Tenant']
                email_col_tenant = [c for c in tenant_df.columns if 'Email' in c or 'email' in c.lower()]
                if email_col_tenant:
                    email_map = dict(zip(tenant_df[email_col_tenant[0]], tenant_df['id_tenant']))
                    df['id_tenant'] = df['Email Tenant'].map(email_map)
                else:
                    df['id_tenant'] = 'Unknown'

            # Deep Scrape
            print("Starting deep scraping for Booking Details...")
            detail_records = []
            booking_labels = ['Tanggal Check-in', 'Tanggal Check-out', 'Penghuni Tambahan', 'Harga Sewa per Bulan', 'Deposit', 'TOTAL']
            
            if 'Detail_Link' in df.columns:
                 for index, row in df.iterrows():
                     href = row['Detail_Link']
                     if href:
                         full_url = href if href.startswith('http') else f"{BASE_URL}{href}"
                         info = await self.scrape_detail_page(full_url, booking_labels)
                         detail_records.append(info)
                     else:
                         detail_records.append({})
                 df.drop(columns=['Detail_Link'], inplace=True)

            if detail_records:
                detail_df = pd.DataFrame(detail_records)
                # Handle dupe column names if scraped data overlaps with table data
                # e.g. 'Harga Sewa per Bulan' might be similar to something else
                df = pd.concat([df.reset_index(drop=True), detail_df.reset_index(drop=True)], axis=1)

            # Restructure
            # Desired: Tanggal Booking, id_tenant, Nama Tenant, Email Tenant, No Kamar, Tipe Kamar, Check-in, Total, Status Pembayaran, Tanggal Check-in, Tanggal Check-out, Penghuni Tambahan, Harga Sewa per Bulan, Deposit, TOTAL
            
            # Map
            col_map = {
                'Kode Booking Fixed': 'Kode Booking', # Not in desired list? User said 'Kode booking --> INV...' in prompt 63, but in 109 desired "Tanggal Booking". Maybe defaults?
                # Wait, user output 109: "Tanggal Booking", "id_tenant"...
                # Did they Drop "Kode Booking"? The prompt says sheets booking became: "Tanggal Booking, ..."
                # It does not list "Kode Booking". I will assume they want to KEEP it or if strictly following list, DROP it?
                # Usually omitting ID is bad, but I will include it if implied or just follow strict list?
                # "Sheets Booking menjadi: Tanggal Booking..." -> It implies strict list.
                # However, "Kode booking --> INV-260183" was requested earlier. 
                # I'll check if "Tanggal Booking" can cover it? No.
                # I will add "Kode Booking" as well to be safe, or just stick to the list if it matches counts.
                # Actually, I'll follow strict list BUT might keep Kode if it seems vital. 
                # Let's stick to the list in Prompt 109.
                
                'Kamar': 'No Kamar',
                # 'Check-in': 'Check-in', # Collides with 'Tanggal Check-in' from detail?
                # User wants both "Check-in" (from table?) and "Tanggal Check-in" (from detail?). 
                # Table usually has Check-in date. Detail has it too.
                # I'll map Table 'Check-in' to 'Check-in'.
                
                # 'Total': 'Total' (Table), 'TOTAL': 'TOTAL' (Detail).
            }
            
            target_cols = ['Tanggal Booking', 'id_tenant', 'Nama Tenant', 'Email Tenant', 'No Kamar', 'Tipe Kamar', 'Check-in', 'Total', 'Status Pembayaran', 'Tanggal Check-in', 'Tanggal Check-out', 'Penghuni Tambahan', 'Harga Sewa per Bulan', 'Deposit', 'TOTAL']
            
            df = self.restructure_data(df, col_map, target_cols)

            self.data['Booking'] = df
            print("Processed Booking data.")
            
    def export_to_excel(self):
        """Export scraped data to a single Excel file."""
        if not self.data:
            print("No data to export.")
            return
            
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{OUTPUT_DIR}/cathalia_data_{timestamp}.xlsx"
        print(f"Exporting to Excel: {filename}...")
        
        try:
            with pd.ExcelWriter(filename, engine='openpyxl') as writer:
                for sheet_name, df in self.data.items():
                    df.to_excel(writer, sheet_name=sheet_name, index=False)
            print("Export complete!")
        except Exception as e:
            print(f"Failed to export to Excel: {e}")

    async def close(self):
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()

async def main():
    print("=== Cathalia Residence Data Scraper ===")
    
    email = "Jjhomestay.info@gmail.com"
    password = "hansen0819"
    
    scraper = CathaliaScraper()
    await scraper.start()
    
    try:
        await scraper.login(email, password)
        await scraper.scrape_tenants()
        await scraper.scrape_rooms()
        await scraper.scrape_bookings()
        
        scraper.export_to_excel()
            
    except Exception as e:
        print(f"An error occurred: {e}")
        if scraper.page:
            try:
                await scraper.page.screenshot(path="error_screenshot.png")
                print("Screenshot saved to error_screenshot.png")
            except: pass
    finally:
        await scraper.close()
        print("Done.")

if __name__ == "__main__":
    asyncio.run(main())
