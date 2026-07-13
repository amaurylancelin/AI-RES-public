#!/usr/bin/env python3
"""
Extract init datetimes from file paths based on basename format.

The basename format is: ${init_nc_name_str}{first_datetime:%Y-%m-%d_%H:%M:%S}_{last_datetime:%Y-%m-%d_%H:%M:%S}.nc

For each file:
1. Extract first and last datetime from basename
2. Add 6 hours to last datetime to get reference_last_datetime
3. Subtract event_days and lead_time from reference_last_datetime to get init_datetime
"""

import argparse
import os
import re
import sys
import cftime
from datetime import timedelta


def parse_basename(basename, init_nc_name_str):
    """
    Parse basename to extract first and last datetime.
    
    Format: ${init_nc_name_str}{first_datetime:%Y-%m-%d_%H:%M:%S}_{last_datetime:%Y-%m-%d_%H:%M:%S}.nc
    
    Args:
        basename: The basename of the file
        init_nc_name_str: The prefix string before the first datetime
        
    Returns:
        tuple: (first_datetime_str, last_datetime_str) or (None, None) if parsing fails
    """
    # Remove the .nc extension
    if basename.endswith('.nc'):
        basename = basename[:-3]
    else:
        return None, None
    
    # Check if basename starts with init_nc_name_str
    if not basename.startswith(init_nc_name_str):
        return None, None
    
    # Remove the prefix
    remaining = basename[len(init_nc_name_str):]
    
    # Use regex to match the datetime pattern: YYYY-MM-DD_HH:MM:SS
    # Pattern matches: 4 digits, dash, 2 digits, dash, 2 digits, underscore, 
    #                  2 digits, colon, 2 digits, colon, 2 digits
    datetime_pattern = r'(\d{4}-\d{2}-\d{2}_\d{2}:\d{2}:\d{2})'
    matches = re.findall(datetime_pattern, remaining)
    
    if len(matches) < 2:
        return None, None
    
    # Convert from format "YYYY-MM-DD_HH:MM:SS" to "YYYY-MM-DD HH:MM:SS"
    first_dt_str = matches[0].replace('_', ' ')
    last_dt_str = matches[1].replace('_', ' ')
    
    return first_dt_str, last_dt_str


def parse_datetime_string(dt_str, calendar):
    """
    Parse a datetime string in format "%Y-%m-%d %H:%M:%S" into a cftime.datetime object.
    
    Args:
        dt_str: Datetime string in format "%Y-%m-%d %H:%M:%S"
        calendar: Calendar type for cftime
        
    Returns:
        cftime.datetime: The parsed datetime object
    """
    # Split the datetime string
    date_part, time_part = dt_str.split(' ')
    year, month, day = map(int, date_part.split('-'))
    hour, minute, second = map(int, time_part.split(':'))
    
    # Create cftime.datetime object
    return cftime.datetime(year, month, day, hour, minute, second, calendar=calendar)


def calculate_init_datetime(last_datetime_str, event_days, lead_time, calendar):
    """
    Calculate init_datetime from last_datetime.
    
    Args:
        last_datetime_str: Last datetime string in format "%Y-%m-%d %H:%M:%S"
        event_days: Number of event days to subtract
        lead_time: Lead time in days to subtract
        calendar: Calendar type for cftime
        
    Returns:
        cftime.datetime: The calculated init_datetime
    """
    # Parse the last datetime
    last_dt = parse_datetime_string(last_datetime_str, calendar)
    
    # Add 6 hours to get reference_last_datetime
    reference_last_dt = last_dt + timedelta(hours=6)
    
    # Subtract event_days and lead_time (in days)
    init_dt = reference_last_dt - timedelta(days=event_days + lead_time)
    
    return init_dt


def main():
    parser = argparse.ArgumentParser(
        description='Extract init datetimes from file paths based on basename format'
    )
    parser.add_argument(
        '--init_nc_filepaths',
        type=str,
        required=True,
        help='Comma-separated list of file paths'
    )
    parser.add_argument(
        '--lead_time',
        type=float,
        required=True,
        help='Lead time in days'
    )
    parser.add_argument(
        '--event_days',
        type=int,
        required=True,
        help='Number of event days'
    )
    parser.add_argument(
        '--calendar',
        type=str,
        required=True,
        help='Calendar type for cftime (e.g., "standard", "gregorian", "noleap", etc.)'
    )
    parser.add_argument(
        '--init_nc_name_str',
        type=str,
        default='plasim_output_postproc_',
        help='Prefix string in basename before first datetime (default: plasim_output_postproc_)'
    )
    
    args = parser.parse_args()
    
    # Split the comma-separated file paths
    filepaths = [fp.strip() for fp in args.init_nc_filepaths.split(',') if fp.strip()]
    
    if not filepaths:
        print("", file=sys.stderr)
        sys.exit(1)
    
    init_datetimes = []
    
    for filepath in filepaths:
        # Get the basename
        basename = os.path.basename(filepath)
        
        # Parse the basename to extract first and last datetime
        first_dt_str, last_dt_str = parse_basename(basename, args.init_nc_name_str)
        
        if first_dt_str is None or last_dt_str is None:
            print(f"Error: Could not parse basename: {basename}", file=sys.stderr)
            sys.exit(1)
        
        # Calculate init_datetime
        try:
            init_dt = calculate_init_datetime(
                last_dt_str,
                args.event_days,
                args.lead_time,
                args.calendar
            )
            
            # Format the datetime
            init_dt_str = init_dt.strftime("%Y-%m-%d %H:%M:%S")
            init_datetimes.append(init_dt_str)
            
        except Exception as e:
            print(f"Error processing {filepath}: {e}", file=sys.stderr)
            sys.exit(1)
    
    # Return comma-separated string
    print(','.join(init_datetimes))
    sys.exit(0)


if __name__ == '__main__':
    main()

