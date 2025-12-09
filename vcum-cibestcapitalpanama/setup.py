""" Setup file """
from setuptools import setup
from setuptools import find_packages
from glob import glob
from os.path import splitext
from os.path import basename
import versioneer

setup(
    name = 'vcum-cibestcapitalpanama',
    description = 'Prueba tecnica para analitico cibest capital panama enfocada en creacion de un monitoreo para deteccion de movimientos atipicos',
    url = 'https://GrupoBancolombia@dev.azure.com/GrupoBancolombia/Vicepresidencia%20de%20Innovaci%C3%B3n%20y%20Transformaci%C3%B3n%20Digital/_git/vcum-cibestcapitalpanama',
    author = 'rgarzon',
    author_email = 'rgarzon@bancolombia.com.co',
    license = '...',
    packages = find_packages('src'),
    package_dir={'': 'src'},
    py_modules=[splitext(basename(path))[0] for path in glob('src/*.py')],
    python_requires='>=3.9.12',
    entry_points = {
        'console_scripts': ['vcum_cibestcapitalpanama = vcum_cibestcapitalpanama.ejecucion:main']
    },
    install_requires = [
        'future_fstrings',
        'orquestador2>=1.3.2',
        'openpyxl>=3.0.10',
        'pandas>=1.3.3',
        'statsmodels>=0.13.2',
        'matplotlib>=3.4.3',
        'scipy>=1.7.1',
        'scikit-learn>=1.14.2',
    ],
    include_package_data = True,
    version=versioneer.get_version(),
    cmdclass=versioneer.get_cmdclass(),
)
