FROM almalinux:8

ENV PYTHON_VERSION=3.9.18
ENV PYENV_ROOT=/home/appuser/.pyenv
ENV PATH="$PYENV_ROOT/bin:$PATH"

ARG USER_ID=1205 # <-- ¿¿¿ ¿¿¿ UID ¿¿
ARG GROUP_ID=1205 # <-- ¿¿¿ ¿¿¿ GID ¿¿


# groupadd -g GROUP_ID appuser ¿¿ groupadd -r appuser ¿ ¿¿¿¿ ¿¿¿¿ ¿¿ ¿¿ ID¿ ¿.
# ¿¿¿¿ ¿¿¿ ID¿ ¿¿¿¿¿.
RUN groupadd -g ${GROUP_ID} -r appuser && useradd -u ${USER_ID} -r -g appuser appuser

# ½Ã½ºÅÛ ¾÷µ¥ÀÌÆ® ¹× pyenv¿Í Python ºôµå¿¡ ÇÊ¿äÇÑ µµ±¸µéÀ» ¼³Ä¡ÇÕ´Ï´Ù. (ROOT ±ÇÇÑ)
RUN yum update -y && \
    yum install -y \
        git \
        gcc \
        make \
        openssl-devel \
        bzip2-devel \
        libffi-devel \
        zlib-devel \
        readline-devel \
        sqlite-devel \
        wget \
        curl \
        llvm-devel \
        gcc-c++ && \
    yum clean all && rm -rf /var/cache/yum

# PYENV_ROOT µð·ºÅä¸®¸¦ »ý¼ºÇÏ°í appuser¿¡°Ô ¼ÒÀ¯±ÇÀ» ³Ñ°ÜÁÝ´Ï´Ù. (ROOT ±ÇÇÑ)
# pyenv ¹× pyenv-virtualenv ÇÃ·¯±×ÀÎÀ» git clone ÇÕ´Ï´Ù.
RUN mkdir -p ${PYENV_ROOT} && chown -R appuser:appuser ${PYENV_ROOT} && \
    git clone https://github.com/pyenv/pyenv.git "$PYENV_ROOT" && \
    git clone https://github.com/pyenv/pyenv-virtualenv.git "$PYENV_ROOT/plugins/pyenv-virtualenv"

# pyenv ÃÊ±âÈ­ ½ºÅ©¸³Æ®¸¦ ½Ã½ºÅÛ Àü¿ª(/etc/profile.d)¿¡ Ãß°¡ÇÕ´Ï´Ù. (ROOT ±ÇÇÑ)
RUN echo 'export PYENV_ROOT="'"${PYENV_ROOT}"'"' >> /etc/profile.d/pyenv.sh && \
    echo 'export PATH="$PYENV_ROOT/bin:$PATH"' >> /etc/profile.d/pyenv.sh && \
    echo 'eval "$(pyenv init --path)"' >> /etc/profile.d/pyenv.sh && \
    echo 'eval "$(pyenv init -)"' >> /etc/profile.d/pyenv.sh && \
    echo 'eval "$(pyenv virtualenv-init -)"' >> /etc/profile.d/pyenv.sh

# appuserÀÇ È¨ µð·ºÅä¸® ±ÇÇÑÀ» ÃÖÁ¾ È®ÀÎÇÏ°í .bashrc¸¦ »ý¼º ¹× ¼ÒÀ¯±Ç º¯°æÇÕ´Ï´Ù. (ROOT ±ÇÇÑ)
RUN mkdir -p /home/appuser && chown -R appuser:appuser /home/appuser && \
    echo '# .bashrc created by Dockerfile' > /home/appuser/.bashrc && \
    chown appuser:appuser /home/appuser/.bashrc

# ÀÌÈÄÀÇ ¸í·ÉÀº appuser ±ÇÇÑÀ¸·Î ½ÇÇàµÇµµ·Ï »ç¿ëÀÚ(appuser)¸¦ ÀüÈ¯ÇÕ´Ï´Ù.
USER appuser
# appuserÀÇ ÀÛ¾÷ µð·ºÅä¸®¸¦ ¼³Á¤ÇÕ´Ï´Ù. (¿©±â¿¡ Ãªº¿ ÄÚµå°¡ ¸¶¿îÆ®µÉ ¿¹Á¤)
WORKDIR /home/appuser/app

# appuserÀÇ .bashrc ÆÄÀÏ¿¡ pyenv È¯°æ ¼³Á¤À» Ãß°¡ÇÕ´Ï´Ù. (appuser ±ÇÇÑÀ¸·Î ½ÇÇà)
RUN echo 'export PYENV_ROOT="'"${PYENV_ROOT}"'"' >> /home/appuser/.bashrc && \
    echo 'export PATH="$PYENV_ROOT/bin:$PATH"' >> /home/appuser/.bashrc && \
    echo 'eval "$(pyenv init --path)"' >> /home/appuser/.bashrc && \
    echo 'eval "$(pyenv init -)"' >> /home/appuser/.bashrc && \
    echo 'eval "$(pyenv virtualenv-init -)"' >> /home/appuser/.bashrc

# pyenv¸¦ »ç¿ëÇÏ¿© ÁöÁ¤µÈ Python ¹öÀüÀ» ¼³Ä¡ÇÏ°í, 'chatbot_env'¶ó´Â °¡»ó È¯°æÀ» »ý¼ºÇÕ´Ï´Ù.
RUN bash -lc "pyenv install $PYTHON_VERSION && pyenv virtualenv $PYTHON_VERSION chatbot_env"

# requirements.txt ÆÄÀÏÀ» ÄÁÅ×ÀÌ³ÊÀÇ ÀÛ¾÷ µð·ºÅä¸®·Î º¹»çÇÕ´Ï´Ù.
COPY requirements.txt .
# pip¸¦ »ç¿ëÇÏ¿© requirements.txt¿¡ ¸í½ÃµÈ ¸ðµç Python ¶óÀÌºê·¯¸®¸¦ ¼³Ä¡ÇÕ´Ï´Ù.
# pyenv È¯°æÀ» sourceÇÏ¿© È°¼ºÈ­ÇÏ°í, pip °æ·Î¸¦ shims/pip·Î ¸í½ÃÀûÀ¸·Î ÁöÁ¤ÇÏ¿© ½ÇÇàÇÕ´Ï´Ù.
RUN bash -lc "source /home/appuser/.bashrc && pyenv local chatbot_env && \
    /home/appuser/.pyenv/shims/pip install --no-cache-dir \
    -r requirements.txt \
    --extra-index-url https://download.pytorch.org/whl/cpu"

# ÄÁÅ×ÀÌ³Ê ½ÃÀÛ ½Ã ½ÇÇàµÉ ±âº» ¸í·É¾îÀÔ´Ï´Ù. bash ½©À» ½ÃÀÛÇÏ¿© ´ëÈ­Çü È¯°æÀ» Á¦°øÇÕ´Ï´Ù.
CMD ["bash"]
