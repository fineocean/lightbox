project('lightbox',
  version: '0.1.0',
  meson_version: '>= 0.62.0',
  license: 'GPL-3.0-or-later',
)

base_id = 'io.github.fineocean.Lightbox'
# -Dvideo_playback=false: the separate app without a video player (see
# lightbox/constants.py). Its own ID, name, command and settings folder, so it
# installs beside the full app.
playback = get_option('video_playback')
app_id = playback ? base_id : base_id + '.NoPlayback'
app_name = playback ? 'Lightbox' : 'Lightbox (No Playback)'
data_name = playback ? 'lightbox' : 'lightbox-noplayback'   # also the command
python = import('python').find_installation('python3')
pkgdatadir = get_option('prefix') / get_option('datadir') / data_name

# The Python package, kept out of site-packages: the launcher adds its folder.
install_subdir('lightbox', install_dir: pkgdatadir,
  exclude_directories: ['__pycache__', 'widgets/__pycache__', 'window/__pycache__'])

# Which build this is, read by lightbox/constants.py.
build_conf = configuration_data()
build_conf.set('PLAYBACK', playback ? 'True' : 'False')
build_conf.set('APP_ID', app_id)
build_conf.set('APP_NAME', app_name)
build_conf.set('DATA_NAME', data_name)
build_conf.set('VERSION', meson.project_version())
configure_file(
  input: 'bin/_build.py.in',
  output: '_build.py',
  configuration: build_conf,
  install: true,
  install_dir: pkgdatadir / 'lightbox',
)

conf = configuration_data()
conf.set('PYTHON', python.full_path())
conf.set('PKGDATADIR', pkgdatadir)
configure_file(
  input: 'bin/lightbox.in',
  output: data_name,
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

install_data('data' / app_id + '.desktop',
  install_dir: get_option('datadir') / 'applications')
install_data('data' / app_id + '.metainfo.xml',
  install_dir: get_option('datadir') / 'metainfo')
# Both builds share the one icon, installed under each one's own ID.
install_data('data/icons/hicolor/scalable/apps' / base_id + '.svg',
  rename: app_id + '.svg',
  install_dir: get_option('datadir') / 'icons/hicolor/scalable/apps')
install_data('data/icons/hicolor/symbolic/apps' / base_id + '-symbolic.svg',
  rename: app_id + '-symbolic.svg',
  install_dir: get_option('datadir') / 'icons/hicolor/symbolic/apps')
foreach icon : ['mosaic', 'heart', 'heart-outline']
  install_data('data/icons/hicolor/scalable/actions' / base_id + '-' + icon + '-symbolic.svg',
    rename: app_id + '-' + icon + '-symbolic.svg',
    install_dir: get_option('datadir') / 'icons/hicolor/scalable/actions')
endforeach

desktop_validate = find_program('desktop-file-validate', required: false)
if desktop_validate.found()
  test('Validate desktop file', desktop_validate,
    args: [meson.project_source_root() / 'data' / app_id + '.desktop'])
endif
appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  test('Validate metainfo', appstreamcli,
    args: ['validate', '--no-net', '--explain',
           meson.project_source_root() / 'data' / app_id + '.metainfo.xml'])
endif

gnome = import('gnome')
gnome.post_install(gtk_update_icon_cache: true, update_desktop_database: true)
