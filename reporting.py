import pandas as pd


def main():
    excel_path = 'HANSENAG0819_679636078.CSV'
    output_filename = 'Mutasi_Report.xlsx'

    depo_amount_categorizer = 1000000
    niko_percentage = 0.15

    # Read CSV
    dataset = pd.read_csv(excel_path, skiprows=4)

    # --- Sheet 1: Mutasi ---

    # 1. Change CR/DB to KREDIT/DEBIT in the 5th column (index 4)
    # We identify the column by index as 'Unnamed: 4' based on previous inspection
    # or better, just grab the column at position 4
    col_at_index_4 = dataset.columns[4]
    dataset[col_at_index_4] = dataset[col_at_index_4].map({'CR': 'KREDIT', 'DB': 'DEBIT'})

    # Rename it for clarity
    dataset.rename(columns={col_at_index_4: 'Tipe Mutasi'}, inplace=True)

    # 2. Add 'Jenis Transaksi' (combine Amount logic and Description logic)
    # First priority: DEPO vs NOT DEPO based on Amount
    dataset['Jenis Transaksi'] = dataset['Amount'].apply(
        lambda x: 'DEPO' if x == depo_amount_categorizer else 'NOT DEPO')

    # Second priority: Override based on Description
    # We use .loc to only update rows that match the condition, preserving previous values
    dataset.loc[dataset['Description'].astype(str).str.contains('NICODEMUS ARIF KAR', na=False), 'Jenis Transaksi'] = 'TRANSFER DANA NICO'
    dataset.loc[dataset['Description'].astype(str).str.contains('SO LI ING', na=False), 'Jenis Transaksi'] = 'TRANSFER DANA INGE'

    # 4. Remove Balance and Branch columns
    mutasi_df = dataset.drop(columns=['Branch', 'Balance'], errors='ignore')
    mutasi_df = mutasi_df.iloc[:-4]

    # --- Sheet 2: Summary ---

    # DEPO SUM
    depo_sum = dataset.loc[
        (dataset['Tipe Mutasi'] == 'KREDIT') & (dataset['Jenis Transaksi'] == 'DEPO'), 'Amount'].sum()

    # Total Income
    total_income = dataset.loc[dataset['Tipe Mutasi'] == 'KREDIT', 'Amount'].sum()

    # Total Expenditure
    total_expenditure = dataset.loc[
        (dataset['Tipe Mutasi'] == 'DEBIT') & (dataset['Jenis Transaksi'] != 'TRANSFER DANA NICO') & (
                    dataset['Jenis Transaksi'] != 'TRANSFER DANA INGE'), 'Amount'].sum()

    # Total Gross Income
    total_gross_income = total_income - depo_sum

    # Total Net Income
    total_net_income = total_gross_income - total_expenditure

    # Total Net Income (Niko)
    total_net_income_niko = total_net_income * niko_percentage

    # Total Net Income (Inge)
    total_net_income_inge = total_net_income * (1 - niko_percentage)

    summary_data = {
        'Description': ['Total Deposit', 'Total Income', 'Total Gross Income', 'Total Expenditure', 'Total Net Income',
                        'Total Net Income (Niko)', 'Total Net Income (Inge)'],
        'Value': [depo_sum, total_income, total_gross_income, total_expenditure, total_net_income,
                  total_net_income_niko, total_net_income_inge]
    }
    summary_df = pd.DataFrame(summary_data)

    # Write to Excel
    print(f"Writing to {output_filename}...")
    try:
        with pd.ExcelWriter(output_filename) as writer:
            mutasi_df.to_excel(writer, sheet_name='Detail Mutasi', index=False)
            summary_df.to_excel(writer, sheet_name='Summary', index=False)
            
            # Get workbook and worksheet objects
            workbook = writer.book
            worksheet_mutasi = writer.sheets['Detail Mutasi']
            worksheet_summary = writer.sheets['Summary']
            
            # Define currency format (IDR/General currency style)
            # effectively: Rp #,##0
            currency_format = workbook.add_format({'num_format': '_("Rp"* #,##0_);_("Rp"* (#,##0);_("Rp"* "-"_);_(@_)'})
            
            # Apply to 'Amount' column in Detail Mutasi
            # 'Amount' is likely the 4th column (index 3) but let's check mutasi_df columns
            # mutasi_df columns: Date, Description, Amount, Tipe Mutasi, Jenis Transaksi using default order roughly
            # Let's dynamically find the index of 'Amount'
            amount_col_idx = mutasi_df.columns.get_loc('Amount')
            # Apply to the column (width optional, but let's set it)
            # xlsxwriter columns are 0-indexed. 
            # Note: pandas writes header, so data starts at row 1.
            # set_column(first_col, last_col, width, cell_format)
            worksheet_mutasi.set_column(amount_col_idx, amount_col_idx, 20, currency_format)
            
            # Apply to 'Value' column in Summary
            # Summary columns: Description, Value   
            value_col_idx = summary_df.columns.get_loc('Value')
            worksheet_summary.set_column(value_col_idx, value_col_idx, 20, currency_format)

            # Optional: Adjust width of Description columns for better visibility
            worksheet_mutasi.set_column(mutasi_df.columns.get_loc('Description'), mutasi_df.columns.get_loc('Description'), 40)
            worksheet_summary.set_column(summary_df.columns.get_loc('Description'), summary_df.columns.get_loc('Description'), 40)

        print("Success!")
    except Exception as e:
        print(f"Error: {e}")


if __name__ == '__main__':
    main()
