"""Small plotting / labelling helpers shared by the production plots."""

import re


def add_data_timestamp(fig, date):
    if date is not None:
        fig.text(0.99, 0.01, f"Data: {date}", ha='right', va='bottom', fontsize=9, color='gray')


def shorten_batch_name(name):
    date_match = re.search(r'\(([^)]+)\)', name)
    date = date_match.group(1) if date_match else ''
    # Drop annotations around the date: "new UBM vendor - Apr 26", "Oct 2025 with laser pre-grooving"
    date = date.split(' - ')[-1].split(' with ')[0].strip()
    for full, abbr in [
        ('January', 'Jan'), ('February', 'Feb'), ('March', 'Mar'), ('April', 'Apr'),
        ('May', 'May'), ('June', 'Jun'), ('July', 'Jul'), ('August', 'Aug'),
        ('September', 'Sep'), ('October', 'Oct'), ('November', 'Nov'), ('December', 'Dec'),
    ]:
        date = date.replace(full, abbr)

    batch_match = re.search(r'batch (\d+(?:\.\d+)?)', name)
    batch_num = batch_match.group(1) if batch_match else ''

    vendor_raw = name.split('Quad')[0].strip()
    vendor_raw = re.sub(r'HPK-HPK in-kind', 'HPK', vendor_raw)
    vendor_raw = re.sub(r'HPK-HPK CERN order', 'HPK-CERN', vendor_raw)
    vendor_raw = re.sub(r'\bV2\b|\bthin\b|\bplanar\b', '', vendor_raw)
    vendor = ' '.join(vendor_raw.split())
    if vendor.startswith('Advafab'):
        vendor = 'Advafab'

    parts = [vendor]
    if batch_num:
        parts.append(batch_num)
    if date:
        parts.append(f"({date})")
    return ' '.join(parts)


def _heatmap_cmap():
    """Shared heatmap palette: matplotlib 'Blues' from a light blue (not white, so small
    non-zero cells stand out from the empty white ones) to navy."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap
    import numpy as np
    return LinearSegmentedColormap.from_list("heat_blues", plt.get_cmap("Blues")(np.linspace(0.18, 1.0, 256)))


HEATMAP_CMAP = _heatmap_cmap()
