import yt_dlp
import os
import sys
import subprocess
import requests
import zipfile
import tempfile
import re


def format_size(bytes_size):
    """Convert bytes to readable format (GB/MB)"""
    if bytes_size >= 1_000_000_000:  # GB
        return f"{bytes_size / 1_000_000_000:.2f} GB"
    elif bytes_size >= 1_000_000:  # MB
        return f"{bytes_size / 1_000_000:.2f} MB"
    elif bytes_size >= 1_000:  # KB
        return f"{bytes_size / 1_000:.2f} KB"
    else:
        return f"{bytes_size} B"


def ensure_ffmpeg():
    """Ensure FFmpeg is available, download if not"""
    try:
        subprocess.run(['ffmpeg', '-version'],
                       capture_output=True,
                       check=True)
        return True
    except:
        print("FFmpeg not found. Attempting to download...")
        return download_ffmpeg_windows()


def download_ffmpeg_windows():
    """Download FFmpeg for Windows"""
    url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"

    print("Downloading FFmpeg...")
    try:
        response = requests.get(url, stream=True)
        response.raise_for_status()

        # Save to temp file
        with tempfile.NamedTemporaryFile(suffix='.zip', delete=False) as tmp:
            for chunk in response.iter_content(chunk_size=8192):
                tmp.write(chunk)
            zip_path = tmp.name

        # Extract
        extract_path = os.path.join(os.path.expanduser("~"), "ffmpeg")
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_path)

        # Find bin folder
        for root, dirs, files in os.walk(extract_path):
            if 'ffmpeg.exe' in files:
                ffmpeg_path = os.path.join(root, 'ffmpeg.exe')
                # Add to PATH for this session
                bin_dir = os.path.dirname(ffmpeg_path)
                os.environ['PATH'] = bin_dir + ';' + os.environ['PATH']
                print(f"✅ FFmpeg installed to: {bin_dir}")
                return True

        print("❌ Could not find ffmpeg.exe in downloaded archive")
        return False

    except Exception as e:
        print(f"❌ Failed to download FFmpeg: {e}")
        return False


def extract_chapters_from_description(description, video_duration):
    """Extract chapter timestamps from video description"""
    if not description:
        return []

    chapters = []
    timestamp_patterns = [
        # Pattern: 00:00 Chapter Title
        r'(\d{1,2}:\d{2})\s+(.+)',
        # Pattern: 0:00:00 Chapter Title
        r'(\d{1,2}:\d{2}:\d{2})\s+(.+)',
        # Pattern: 00:00 - Chapter Title
        r'(\d{1,2}:\d{2})\s*[-–]\s*(.+)',
        # Pattern: 00:00 Chapter Title (with parentheses)
        r'(\d{1,2}:\d{2})\s*[)]\s*(.+)',
        # Pattern: (00:00) Chapter Title
        r'[(\[](\d{1,2}:\d{2})[)\]]\s+(.+)',
    ]

    print("📝 Searching for timestamps in description...")
    lines_checked = 0
    lines_with_timestamps = 0

    # Check each line of the description
    for line in description.split('\n'):
        lines_checked += 1
        line = line.strip()
        if not line:
            continue

        for pattern in timestamp_patterns:
            matches = re.findall(pattern, line)
            for match in matches:
                timestamp_str = match[0]
                chapter_title = match[1].strip()

                # Convert timestamp to seconds
                try:
                    if ':' in timestamp_str:
                        parts = timestamp_str.split(':')
                        if len(parts) == 2:  # MM:SS
                            minutes, seconds = map(int, parts)
                            start_time = minutes * 60 + seconds
                        elif len(parts) == 3:  # HH:MM:SS
                            hours, minutes, seconds = map(int, parts)
                            start_time = hours * 3600 + minutes * 60 + seconds
                        else:
                            continue
                    else:
                        continue

                    # Skip if timestamp is beyond video duration
                    if start_time > video_duration:
                        continue

                    # Add chapter
                    chapters.append({
                        'start_time': start_time,
                        'title': chapter_title[:200],  # Limit title length
                        'timestamp': timestamp_str
                    })
                    lines_with_timestamps += 1
                    break  # Move to next line after finding a match
                except ValueError:
                    continue

    # Sort chapters by timestamp
    chapters.sort(key=lambda x: x['start_time'])

    # Remove duplicate timestamps (within 5 seconds)
    unique_chapters = []
    last_time = -10
    for chapter in chapters:
        if chapter['start_time'] - last_time > 5:
            unique_chapters.append(chapter)
            last_time = chapter['start_time']

    print(f"   Found {len(unique_chapters)} potential chapters in description")
    return unique_chapters


def get_available_formats(url):
    """Get available video formats with their resolutions and sizes"""
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'extract_flat': False,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

            formats = []
            for f in info.get('formats', []):
                if f.get('vcodec') != 'none':  # Only video formats
                    format_info = {
                        'format_id': f['format_id'],
                        'resolution': f.get('resolution', 'N/A'),
                        'height': f.get('height'),
                        'width': f.get('width'),
                        'ext': f.get('ext', 'N/A'),
                        'filesize': f.get('filesize') or f.get('filesize_approx'),
                        'vcodec': f.get('vcodec', 'N/A'),
                        'acodec': f.get('acodec', 'N/A'),
                    }
                    formats.append(format_info)

            # Get available subtitles
            subtitles = info.get('subtitles', {})
            english_subs = subtitles.get('en', [])

            # Check if we can extract chapters from description
            description_chapters = []
            if not info.get('chapters'):
                description = info.get('description', '')
                duration = info.get('duration', 0)
                description_chapters = extract_chapters_from_description(
                    description, duration)

            return {
                'title': info.get('title', 'Unknown'),
                'duration': info.get('duration', 0),
                'formats': formats,
                'subtitles': english_subs,
                'chapters': info.get('chapters', []),
                'description_chapters': description_chapters,
                'description': info.get('description', '')[:500] + ('...' if len(info.get('description', '')) > 500 else '')
            }

    except Exception as e:
        print(f"❌ Error getting video info: {e}")
        return None


def choose_format(formats):
    """Let user choose a format with size information"""
    print("\n📊 Available formats:")
    print("=" * 80)
    print(f"{'No.':<4} {'Format ID':<12} {'Resolution':<12} {'Size':<15} {'Codec':<20} {'Ext'}")
    print("-" * 80)

    # Filter and sort formats by resolution height (descending)
    filtered_formats = []
    seen_resolutions = set()

    # First, collect best formats for each resolution
    for f in sorted(formats, key=lambda x: x.get('height') or 0, reverse=True):
        if f.get('height'):
            if f['height'] not in seen_resolutions:
                seen_resolutions.add(f['height'])
                filtered_formats.append(f)
        else:
            # If no height, include it anyway
            filtered_formats.append(f)

    # Display filtered formats
    for i, f in enumerate(filtered_formats, 1):
        format_id = f['format_id']
        resolution = f['resolution']
        height = f.get('height', 0)

        # Create resolution string
        if height:
            res_str = f"{height}p"
        else:
            res_str = resolution or "Unknown"

        # Format size
        filesize = f.get('filesize')
        size_str = format_size(filesize) if filesize else "Unknown"

        # Codec info
        vcodec = f.get('vcodec', 'N/A').split('.')[0]  # Simplify codec name
        acodec = f.get('acodec', 'N/A')
        if acodec != 'none':
            codec_str = f"V:{vcodec[:8]}, A:{acodec[:8]}"
        else:
            codec_str = f"V:{vcodec[:8]}, No Audio"

        print(
            f"{i:<4} {format_id:<12} {res_str:<12} {size_str:<15} {codec_str:<20} {f['ext']}")

    print("=" * 80)

    # Let user choose
    while True:
        try:
            choice = input(
                f"\nChoose format (1-{len(filtered_formats)}) or enter format ID: ").strip()

            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(filtered_formats):
                    selected = filtered_formats[idx]
                    break
                else:
                    print(
                        f"Please enter a number between 1 and {len(filtered_formats)}")
            else:
                # Check if it's a valid format ID
                matching = [f for f in formats if f['format_id'] == choice]
                if matching:
                    selected = matching[0]
                    break
                else:
                    print(f"Format ID '{choice}' not found. Try again.")

        except ValueError:
            print("Invalid input. Please try again.")

    # Show confirmation
    filesize = selected.get('filesize')
    size_str = format_size(filesize) if filesize else "Unknown size"
    print(f"\n✅ Selected: {selected.get('resolution', 'Unknown resolution')}")
    print(f"   Estimated size: {size_str}")
    print(
        f"   Format: {selected.get('ext')} | Codec: {selected.get('vcodec')}")

    return selected['format_id']


def download_with_chapters(url, output_dir="downloads"):
    """Download video with chapters, subtitles, and format selection"""

    # Ensure FFmpeg
    if not ensure_ffmpeg():
        print("\n❌ Please install FFmpeg manually:")
        print("   Download from: https://github.com/BtbN/FFmpeg-Builds/releases")
        print("   Extract and add to PATH")
        return

    # Get video info
    print("⏳ Getting video information...")
    video_info = get_available_formats(url)
    if not video_info:
        return

    print(f"\n🎬 Title: {video_info['title']}")
    duration = video_info['duration']
    hours = duration // 3600
    minutes = (duration % 3600) // 60
    seconds = duration % 60
    print(f"⏱️  Duration: {hours:02d}:{minutes:02d}:{seconds:02d}")

    # Check for chapters
    chapters = video_info['chapters']
    description_chapters = video_info['description_chapters']

    use_description_chapters = False
    if chapters:
        print(f"\n📖 Video has {len(chapters)} chapters")
    elif description_chapters:
        print(
            f"\n📖 Found {len(description_chapters)} chapters in description!")
        print("   Example chapters found:")
        for i, chapter in enumerate(description_chapters[:3], 1):
            hours = int(chapter['start_time'] // 3600)
            minutes = int((chapter['start_time'] % 3600) // 60)
            seconds = int(chapter['start_time'] % 60)
            print(
                f"   {i}. [{hours:02d}:{minutes:02d}:{seconds:02d}] {chapter['title'][:50]}...")

        if len(description_chapters) > 3:
            print(f"   ... and {len(description_chapters) - 3} more")

        choice = input(
            "\nUse these description timestamps as chapters? (y/n): ").strip().lower()
        if choice in ['y', 'yes']:
            use_description_chapters = True
            chapters = description_chapters
    else:
        print("\n📖 No chapters found in video or description")

    # Check for subtitles
    english_subs = video_info['subtitles']
    download_subs = False

    if english_subs:
        print(f"\n📝 English subtitles available!")
        subtitle_choice = input(
            "Do you want to download English subtitles? (y/n): ").strip().lower()
        download_subs = subtitle_choice in ['y', 'yes']
    else:
        print(f"\n📝 No English subtitles available")

    # Let user choose format
    format_id = choose_format(video_info['formats'])

    # Ensure output directory
    os.makedirs(output_dir, exist_ok=True)

    # Configure yt-dlp
    ydl_opts = {
        'outtmpl': os.path.join(output_dir, '%(title)s.%(ext)s'),
        # Use selected format + best audio
        'format': f'{format_id}+bestaudio/best',
        'merge_output_format': 'mp4',
        'writeinfojson': True,
        'progress_hooks': [progress_hook],
    }

    # Add chapters if available
    if chapters:
        ydl_opts['postprocessors'] = [{
            'key': 'FFmpegMetadata',
            'add_chapters': True,
        }]

        # If using description chapters, we need to add them manually
        if use_description_chapters:
            # We'll use a hook to add chapters from description
            def add_description_chapters(info_dict, ydl):
                if not info_dict.get('chapters'):
                    info_dict['chapters'] = chapters
                return info_dict

            ydl_opts['postprocessor_hooks'] = [add_description_chapters]

    # Add subtitle options if requested
    if download_subs:
        ydl_opts['writesubtitles'] = True
        ydl_opts['subtitleslangs'] = ['en']
        ydl_opts['writeautomaticsub'] = True
        if 'postprocessors' not in ydl_opts:
            ydl_opts['postprocessors'] = []
        ydl_opts['postprocessors'].append({
            'key': 'FFmpegEmbedSubtitle',
        })
        print("📝 Will download and embed English subtitles")

    # Download
    try:
        print(f"\n📥 Downloading: {url}")
        print(f"   Format: {format_id}")
        if download_subs:
            print(f"   With English subtitles")
        if chapters:
            print(f"   With {len(chapters)} chapters")

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

            # Get final filename
            filename = ydl.prepare_filename(info)
            if filename.endswith('.webm'):
                filename = filename[:-5] + '.mp4'
            elif filename.endswith('.part'):
                filename = filename[:-5]

            print(f"\n✅ Download complete!")
            print(f"📁 File: {os.path.basename(filename)}")
            print(f"📁 Location: {os.path.dirname(filename)}")

            # Show final file size
            if os.path.exists(filename):
                file_size = os.path.getsize(filename)
                print(f"💾 Final size: {format_size(file_size)}")

            # Show chapters
            if chapters:
                print(f"\n📖 Chapters embedded: {len(chapters)}")
                # Show first 8 chapters
                for i, chapter in enumerate(chapters[:8], 1):
                    start = chapter.get('start_time', 0)
                    hours = int(start // 3600)
                    minutes = int((start % 3600) // 60)
                    seconds = int(start % 60)
                    title = chapter.get('title', 'Unknown')
                    if len(title) > 50:
                        title = title[:47] + "..."
                    print(
                        f"   {i:2d}. [{hours:02d}:{minutes:02d}:{seconds:02d}] {title}")
                if len(chapters) > 8:
                    print(f"   ... and {len(chapters) - 8} more chapters")

    except Exception as e:
        print(f"❌ Error: {e}")


def progress_hook(d):
    """Progress hook to show download progress"""
    if d['status'] == 'downloading':
        # Show progress if we have total bytes
        if d.get('total_bytes'):
            percent = (d['downloaded_bytes'] / d['total_bytes']) * 100
            print(
                f"\r   Progress: {percent:.1f}% ({format_size(d['downloaded_bytes'])} / {format_size(d['total_bytes'])})", end='')
        elif d.get('total_bytes_estimate'):
            percent = (d['downloaded_bytes'] / d['total_bytes_estimate']) * 100
            print(f"\r   Progress: {percent:.1f}% (approx)", end='')
        else:
            print(
                f"\r   Downloaded: {format_size(d.get('downloaded_bytes', 0))}", end='')
    elif d['status'] == 'finished':
        print(f"\r   Download finished. Merging streams...")


# Simple usage
if __name__ == "__main__":
    if len(sys.argv) > 1:
        url = sys.argv[1]
        download_with_chapters(url)
    else:
        url = input("Enter YouTube URL: ")
        download_with_chapters(url)
