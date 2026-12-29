FROM maven@sha256:1a352420f7aba21f5ad08df31bab55f74c013fb491f1ae8ab1dd7ff9ed698584
WORKDIR /validator
COPY lib/ lib/
COPY classes/ classes/
COPY *.java ./
RUN echo "log4j.rootLogger=OFF" > classes/log4j.properties && javac -cp "classes:lib/*" *.java
USER 65534:65534
ENTRYPOINT ["timeout","100","java","-Xmx768m","-cp",".:classes:lib/*","Offline"]


