"""Paper 2 (After Authorization, ACM TOPS): experiment runners E-R1 to E-R7 and E6'.

Every runner reads archived inputs only (measurements in results/paper2/raw,
config files and fixed seeds) and writes tables, figures and derived JSON
under results/paper2. No runner needs a key or a network connection; a runner
whose measured inputs are missing reports that it skipped and why.
"""
